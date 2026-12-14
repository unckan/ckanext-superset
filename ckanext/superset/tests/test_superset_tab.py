from types import SimpleNamespace
import pytest
import logging
from ckan.lib.helpers import url_for
from ckan.plugins import toolkit
from ckan.tests import factories
from ckanext.superset.tests.factories import SupersetDataset


log = logging.getLogger(__name__)


@pytest.fixture
def setup_data():
    """Fixture para crear datos de prueba"""
    obj = SimpleNamespace()
    obj.sysadmin = factories.SysadminWithToken()
    obj.user_regular = factories.UserWithToken()
    obj.user_member_admin = factories.UserWithToken()
    obj.organization = factories.Organization()
    return obj


# Added ckan_config decorators to inject Superset values
@pytest.mark.usefixtures('with_plugins', 'clean_db', 'clean_index')
class TestSupersetViews:
    """Tests para las vistas de Superset"""

    def test_index_sysadmin_can_access(self, app_httpx_mocked, setup_data):
        """Test para verificar que un sysadmin puede acceder a la vista de Superset"""
        auth_headers = {
            "Authorization": setup_data.sysadmin["token"],
            "X-CSRF-Token": "test_csrf_token"
        }
        url = url_for('superset_blueprint.index')
        response = app_httpx_mocked.get(url, headers=auth_headers)
        assert response.status_code == 200, f"Esperado 200, pero recibió {response.status_code}"
        assert 'Superset charts' in response.body, "No se encontró el texto esperado en la respuesta"

    def test_index_non_sysadmin_cannot_access(self, app_httpx_mocked, setup_data):
        """Test para verificar que un usuario no sysadmin no puede acceder a la vista de Superset"""
        auth = {"Authorization": setup_data.user_regular['token']}
        url = url_for('superset_blueprint.index')
        response = app_httpx_mocked.get(url, headers=auth)
        assert response.status_code == 403

    def test_create_dataset_sysadmin_can_create(self, app_httpx_mocked, setup_data):
        """Test para verificar que un sysadmin puede crear un dataset"""
        auth_headers = {
            "Authorization": setup_data.sysadmin["token"],
            "X-CSRF-Token": "test_csrf_token"
        }
        chart_id = 32
        url = url_for('superset_blueprint.create_dataset', chart_id=chart_id)
        response = app_httpx_mocked.get(url, headers=auth_headers)
        assert response.status_code == 200, "El endpoint no respondió correctamente"
        assert 'Create CKAN dataset from Superset dataset' in response.body, "No se encontró el texto esperado"

        # Simular el envío del formulario para crear un dataset
        data = {
            'ckan_dataset_title': 'Test Dataset',
            'ckan_dataset_notes': 'Some notes',
            'ckan_organization_id': setup_data.organization['id'],
            'ckan_dataset_private': False,
            'ckan_dataset_resource_name': "test_resource.csv",
        }
        response = app_httpx_mocked.post(url, headers=auth_headers, data=data)
        assert response.status_code == 200, f"Se esperaba un 200, pero se recibió {response.status_code}"
        expected_message = 'Dataset created successfully and added to the selected groups.'
        assert expected_message in response.body, "El mensaje de éxito no está presente"

        # Verify that the created dataset can be queried
        dataset_url = url_for('dataset.read', id='test-dataset')
        dataset_response = app_httpx_mocked.get(dataset_url, headers=auth_headers)
        assert dataset_response.status_code == 200, "El dataset creado no está disponible."
        assert 'Test Dataset' in dataset_response.body, "El título del dataset no está presente en la respuesta."

    def test_create_dataset_non_sysadmin_cannot_create(self, app_httpx_mocked, setup_data):
        """Test para verificar que un usuario no sysadmin no puede crear un dataset"""
        auth = {"Authorization": setup_data.user_regular['token']}
        chart_id = 'test_chart'
        url = url_for('superset_blueprint.create_dataset', chart_id=chart_id)
        response = app_httpx_mocked.get(url, extra_environ=auth, expect_errors=True)
        assert response.status_code == 403
        assert 'Forbidden' in response.body

    def test_update_dataset_sysadmin_can_update(self, app_httpx_mocked, setup_data):
        """Test para verificar que un sysadmin puede actualizar un dataset"""
        auth_headers = {
            "Authorization": setup_data.sysadmin["token"],
            "X-CSRF-Token": "test_csrf_token"
        }
        chart_id = '32'
        # First, create the dataset
        create_url = url_for('superset_blueprint.create_dataset', chart_id=chart_id)
        create_data = {
            'ckan_dataset_title': 'Test Dataset',
            'ckan_dataset_notes': 'Some notes',
            'ckan_organization_id': setup_data.organization['id'],
            'ckan_dataset_private': False,
            'ckan_dataset_resource_name': "test_resource.csv",
        }
        create_response = app_httpx_mocked.post(create_url, headers=auth_headers, data=create_data)
        assert create_response.status_code == 200, f"Error al crear dataset: {create_response.status_code}"
        expected_message = 'Dataset created successfully'
        assert expected_message in create_response.body, "El mensaje de éxito no está presente en la respuesta."

        # Verify that the created dataset can be queried
        pkg = toolkit.get_action('package_show')(
            {'user': setup_data.sysadmin['name']},
            {'id': 'test-dataset'}
        )
        resources = pkg.get('resources')
        resource = resources[0]
        original_resource_name = resource['name']
        assert original_resource_name == 'test_resource.csv', "El nombre del recurso no coincide con el esperado."

        # Update the dataset
        update_url = url_for('superset_blueprint.update_dataset', chart_id=chart_id)
        update_response = app_httpx_mocked.post(update_url, headers=auth_headers)
        assert update_response.status_code == 200, f"Se esperaba un 200, pero se recibió {update_response.status_code}"
        assert 'updated successfully' in update_response.body, "El mensaje de éxito no está presente en la respuesta."

        # Resource name must remain the same after update
        pkg = toolkit.get_action('package_show')(
            {'user': setup_data.sysadmin['name']},
            {'id': 'test-dataset'}
        )
        resources = pkg.get('resources')
        resource = resources[0]
        updated_resource_name = resource['name']
        assert updated_resource_name == original_resource_name, "El nombre del recurso cambió después de la actualización."

    def test_update_dataset_non_sysadmin_cannot_update(self, app_httpx_mocked, setup_data):
        """A non-sysadmin without package_update rights gets 403 even after the auth refactor."""
        # First create the dataset as sysadmin so the chart_id resolves to a real package.
        sysadmin_headers = {
            "Authorization": setup_data.sysadmin["token"],
            "X-CSRF-Token": "test_csrf_token"
        }
        chart_id = '32'
        create_url = url_for('superset_blueprint.create_dataset', chart_id=chart_id)
        create_data = {
            'ckan_dataset_title': 'Test Dataset',
            'ckan_dataset_notes': 'Some notes',
            'ckan_organization_id': setup_data.organization['id'],
            'ckan_dataset_private': False,
            'ckan_dataset_resource_name': "test_resource.csv",
        }
        app_httpx_mocked.post(create_url, headers=sysadmin_headers, data=create_data)

        # Now try as a regular user with no relation to the dataset's org
        auth_headers = {
            "Authorization": setup_data.user_regular["token"],
            "X-CSRF-Token": "test_csrf_token"
        }
        url = url_for('superset_blueprint.update_dataset', chart_id=chart_id)
        response = app_httpx_mocked.post(url, headers=auth_headers, expect_errors=True)
        assert response.status_code == 403, f"Expected 403, got {response.status_code}"

    def test_list_databases_sysadmin_can_access(self, app_httpx_mocked, setup_data):
        """Test para verificar que un sysadmin puede acceder a la lista de bases de datos"""
        auth_headers = {
            "Authorization": setup_data.sysadmin["token"],
            "X-CSRF-Token": "test_csrf_token"
        }
        url = url_for('superset_blueprint.list_databases')
        response = app_httpx_mocked.get(url, headers=auth_headers)
        assert response.status_code == 200, f"Se esperaba un 200, pero se recibió {response.status_code}"
        assert 'databases' in response.body, "No se encontró la clave 'databases' en la respuesta"

    def test_list_databases_non_sysadmin_cannot_access(self, app_httpx_mocked, setup_data):
        """Test para verificar que un usuario no sysadmin no puede acceder a la lista de bases de datos"""
        auth = {"Authorization": setup_data.user_regular['token']}
        url = url_for('superset_blueprint.list_databases')
        response = app_httpx_mocked.get(url, extra_environ=auth, expect_errors=True)
        assert response.status_code == 403

    def test_member_admin_cant_see(self, app, setup_data):
        """Test para verificar que un usuario miembro de una organización no puede acceder a la vista de Superset"""
        auth = {"Authorization": setup_data.user_member_admin['token']}
        url = url_for('superset_blueprint.index')
        response = app.get(url, headers=auth)
        assert response.status_code == 403
        assert 'Superset' not in response.body

    def test_sysadmin_can_see(self, app, setup_data):
        """Test para verificar que un sysadmin puede ver la vista de Superset"""
        auth = {"Authorization": setup_data.sysadmin['token']}
        url = url_for('admin.index')
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Superset' in response.body

    def test_member_admin_cant_see_superset(self, app, setup_data):
        """Test para verificar que un usuario miembro de una organización no puede ver la vista de Superset"""
        auth = {"Authorization": setup_data.user_member_admin['token']}
        url = url_for('admin.index')
        response = app.get(url, headers=auth)
        assert response.status_code == 403
        assert 'Superset' not in response.body


@pytest.mark.usefixtures('with_plugins', 'clean_db', 'clean_index')
class TestSupersetSyncTab:
    """Tests for the 'Apache Superset sync' tab visibility on the package page."""

    def test_tab_hidden_for_anonymous_user(self, app):
        org = factories.Organization()
        pkg = SupersetDataset(owner_org=org['id'])
        response = app.get(url_for('dataset.read', id=pkg['name']))
        assert response.status_code == 200
        assert 'Apache Superset sync' not in response.body

    def test_tab_visible_for_sysadmin_with_chart_id(self, app, setup_data):
        """Tab is shown when the package has superset_chart_id and user has package_update access."""
        org = factories.Organization()
        pkg = SupersetDataset(owner_org=org['id'])
        auth = {"Authorization": setup_data.sysadmin['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' in response.body

    def test_tab_hidden_without_chart_id(self, app, setup_data):
        """Tab is not shown when the package lacks the superset_chart_id extra."""
        org = factories.Organization()
        pkg = factories.Dataset(owner_org=org['id'])
        auth = {"Authorization": setup_data.sysadmin['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' not in response.body

    def test_tab_hidden_for_user_without_package_update(self, app, setup_data):
        """Tab is not shown for a user who lacks package_update permission."""
        org = factories.Organization()
        pkg = SupersetDataset(owner_org=org['id'])
        # user_regular is not a member of the org, so has no package_update right
        auth = {"Authorization": setup_data.user_regular['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' not in response.body

    def test_tab_visible_for_org_editor(self, app, setup_data):
        """Org editor has package_update, so the tab must be visible."""
        editor = factories.UserWithToken()
        org = factories.Organization(users=[{'name': editor['name'], 'capacity': 'editor'}])
        pkg = SupersetDataset(owner_org=org['id'])
        auth = {"Authorization": editor['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' in response.body

    def test_tab_hidden_for_org_member(self, app, setup_data):
        """Org member (read-only) lacks package_update, so the tab must be hidden."""
        member = factories.UserWithToken()
        org = factories.Organization(users=[{'name': member['name'], 'capacity': 'member'}])
        pkg = SupersetDataset(owner_org=org['id'])
        auth = {"Authorization": member['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' not in response.body

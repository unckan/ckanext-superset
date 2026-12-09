from types import SimpleNamespace
from urllib.parse import urljoin
import pytest
import logging
from ckan.lib.helpers import url_for
from ckan.plugins import toolkit
from ckan.tests import factories
from lxml import html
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

    @pytest.mark.ckan_config('WTF_CSRF_ENABLED', True)
    @pytest.mark.ckan_config('ckan.site_url', 'http://test.ckan.net')
    @pytest.mark.ckan_config('SESSION_COOKIE_DOMAIN', 'test.ckan.net')
    @pytest.mark.ckan_config('SESSION_TYPE', 'cookie')
    def test_update_dataset_sysadmin_can_update(self, app_httpx_mocked, setup_data):
        # Use a single client so session cookies (login + CSRF token) persist
        # across requests. On CKAN 2.11, CKANTestApp.get/post create a new
        # client (with an empty cookie jar) on every call.
        app = app_httpx_mocked.test_client()
        password = 'Superset-test-password123'
        sysadmin = factories.Sysadmin(password=password)

        login_url = url_for('user.login')
        login_page = app.get(login_url)
        login_form, = html.fromstring(login_page.body).xpath('//form[.//input[@name="login"]]')
        login_form.fields['login'] = sysadmin['name']
        login_form.fields['password'] = password
        login_action = urljoin(login_url, login_form.get('action', ''))
        login_response = app.post(login_action, data=dict(login_form.form_values()))
        assert login_response.status_code == 200

        chart_id = '32'
        create_url = url_for('superset_blueprint.create_dataset', chart_id=chart_id)
        create_page = app.get(create_url)
        assert create_page.status_code == 200
        create_form, = html.fromstring(create_page.body).xpath('//form[@action=$url]', url=create_url)
        csrf_field = toolkit.config.get('WTF_CSRF_FIELD_NAME', 'csrf_token')
        resource_name = 'test_resource.csv'
        create_response = app.post(create_form.action, data={
            csrf_field: create_form.fields[csrf_field],
            'ckan_dataset_title': 'Test Dataset',
            'ckan_organization_id': setup_data.organization['id'],
            'ckan_dataset_resource_name': resource_name,
        })
        assert create_response.status_code == 200
        assert 'Dataset created successfully' in create_response.body

        index_page = app.get(url_for('superset_blueprint.index'))
        assert index_page.status_code == 200
        update_url = url_for('superset_blueprint.update_dataset', chart_id=chart_id)
        update_form, = html.fromstring(index_page.body).xpath('//form[@action=$url]', url=update_url)
        assert update_form.method == 'POST'
        form_data = dict(update_form.form_values())
        assert form_data[csrf_field]

        update_response = app.post(update_form.action, data=form_data)
        assert update_response.status_code == 200
        assert 'updated successfully' in update_response.body

        pkg = toolkit.get_action('package_show')(
            {'user': sysadmin['name']},
            {'id': 'test-dataset'}
        )
        assert pkg['resources'][0]['name'] == resource_name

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

    def test_tab_visible_for_sysadmin_with_chart_id(self, app, setup_data):
        """Tab is shown when the package has superset_chart_id and user has package_patch access."""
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

    def test_tab_hidden_for_user_without_package_patch(self, app, setup_data):
        """Tab is not shown for a user who lacks package_patch permission."""
        org = factories.Organization()
        pkg = SupersetDataset(owner_org=org['id'])
        # user_regular is not a member of the org, so has no package_patch right
        auth = {"Authorization": setup_data.user_regular['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' not in response.body

    def test_tab_visible_for_org_editor(self, app, setup_data):
        """Org editor has package_patch, so the tab must be visible."""
        editor = factories.UserWithToken()
        org = factories.Organization(users=[{'name': editor['name'], 'capacity': 'editor'}])
        pkg = SupersetDataset(owner_org=org['id'])
        auth = {"Authorization": editor['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' in response.body

    def test_tab_hidden_for_org_member(self, app, setup_data):
        """Org member (read-only) lacks package_patch, so the tab must be hidden."""
        member = factories.UserWithToken()
        org = factories.Organization(users=[{'name': member['name'], 'capacity': 'member'}])
        pkg = SupersetDataset(owner_org=org['id'])
        auth = {"Authorization": member['token']}
        url = url_for('dataset.read', id=pkg['name'])
        response = app.get(url, headers=auth)
        assert response.status_code == 200
        assert 'Apache Superset sync' not in response.body

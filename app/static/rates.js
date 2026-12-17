// Rates tab: rate categories, internal and banned domains, and the category of a user.

function rateBadge(user) {
    if (!user.rate_category) return '';
    const automatic = user.rate_automatic ? ' <small title="By email domain">auto</small>' : '';
    return `<span class="badge badge-role">${escapeHtml(user.rate_category)}</span>${automatic}`;
}

async function fetchJson(url) {
    const response = await fetch(url);
    if (!response.ok) throw new Error(await errorMessage(response));
    return response.json();
}

async function loadRates() {
    loadCategories();
    loadDomains('internal', '/api/admin/internal-domains');
    loadDomains('banned', '/api/admin/banned-domains');
    loadOverrides();
}

async function loadCategories() {
    const tbody = document.getElementById('categoriesTableBody');
    try {
        const categories = await fetchJson('/api/admin/rate-categories');
        setCount('categories', categories.length);
        tbody.innerHTML = categories.map(category => `
            <tr>
                <td><span class="badge badge-role">${escapeHtml(category.name)}</span>${category.automatic ? ' <small>automatic</small>' : ''}</td>
                <td>${escapeHtml(category.description || '')}</td>
                <td>${category.user_count}</td>
                <td>
                    <button class="btn btn-small" data-action="edit-category" data-category="${escapeHtml(JSON.stringify(category))}">Edit</button>
                    ${category.automatic ? '' : `<button class="btn btn-small btn-danger" data-action="delete-category" data-id="${escapeHtml(category.id)}" data-name="${escapeHtml(category.name)}" data-users="${category.user_count}">Delete</button>`}
                </td>
            </tr>`).join('');
    } catch (error) {
        setCount('categories', null);
        tbody.innerHTML = '<tr><td colspan="4" class="empty">Failed to load categories</td></tr>';
    }
}

function editCategory(category) {
    document.getElementById('categoryId').value = category.id;
    const name = document.getElementById('categoryName');
    name.value = category.name;
    name.disabled = category.automatic;
    document.getElementById('categoryDescription').value = category.description || '';
    document.getElementById('categoryFormTitle').textContent = `Edit Category ${category.name}`;
    document.getElementById('categorySubmit').textContent = 'Save Category';
    document.getElementById('categoryCancel').style.display = '';
    (category.automatic ? document.getElementById('categoryDescription') : name).focus();
}

function cancelCategoryEdit() {
    document.getElementById('categoryForm').reset();
    document.getElementById('categoryId').value = '';
    document.getElementById('categoryName').disabled = false;
    document.getElementById('categoryFormTitle').textContent = 'Create Category';
    document.getElementById('categorySubmit').textContent = 'Create Category';
    document.getElementById('categoryCancel').style.display = 'none';
}

document.getElementById('categoryForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const id = document.getElementById('categoryId').value;
    const name = document.getElementById('categoryName');
    const body = {description: document.getElementById('categoryDescription').value.trim()};
    if (!name.disabled) body.name = name.value.trim();
    const response = await fetch(id ? `/api/admin/rate-categories/${encodeURIComponent(id)}` : '/api/admin/rate-categories', {
        method: id ? 'PATCH' : 'POST',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify(body),
    });
    if (!response.ok) {
        alert('Saving the category failed: ' + await errorMessage(response));
        return;
    }
    cancelCategoryEdit();
    loadCategories();
    loadOverrides();
});

async function deleteCategory(id, name, users) {
    const holders = users === '0' ? '' : ` ${users} user(s) go back to automatic (by email domain).`;
    if (!confirm(`Delete category ${name}?${holders}`)) return;
    const response = await fetch(`/api/admin/rate-categories/${encodeURIComponent(id)}`, {
        method: 'DELETE',
        headers: csrfHeaders(),
    });
    if (!response.ok) alert('Deleting the category failed: ' + await errorMessage(response));
    loadCategories();
    loadOverrides();
}

// The internal and the banned domains: the same form, kept in two lists.
function showDomains(kind, domains) {
    document.getElementById(`${kind}Domains`).value = domains.join('\n');
    setCount(`${kind}Domains`, domains.length);
}

async function loadDomains(kind, url) {
    try {
        showDomains(kind, (await fetchJson(url)).domains);
    } catch (error) {
        setCount(`${kind}Domains`, null);
        alert(`Loading the ${kind} domains failed: ${error.message}`);
    }
}

function saveDomainsOnSubmit(kind, save) {
    document.getElementById(`${kind}DomainsForm`).addEventListener('submit', async (event) => {
        event.preventDefault();
        const domains = document.getElementById(`${kind}Domains`).value.split(/[\s,]+/).filter(Boolean);
        const response = await save({
            headers: csrfHeaders({'Content-Type': 'application/json'}),
            body: JSON.stringify({domains}),
        });
        if (!response.ok) {
            alert(`Saving the ${kind} domains failed: ${await errorMessage(response)}`);
            return;
        }
        showDomains(kind, (await response.json()).domains);
        alert(`The ${kind} domains are saved.`);
    });
}

saveDomainsOnSubmit('internal', (request) => fetch('/api/admin/internal-domains', {method: 'PUT', ...request}));
saveDomainsOnSubmit('banned', (request) => fetch('/api/admin/banned-domains', {method: 'PUT', ...request}));

async function loadOverrides() {
    const tbody = document.getElementById('overridesTableBody');
    try {
        const response = await fetch('/api/admin/rate-overrides');
        if (!response.ok) throw new Error(await errorMessage(response));
        const users = await response.json();
        setCount('overrides', response.headers.get('X-Total-Count'));
        tbody.innerHTML = users.length === 0
            ? '<tr><td colspan="4" class="empty">None: every category follows from the email domain</td></tr>'
            : users.map(user => `
            <tr>
                <td>${escapeHtml(user.email)}</td>
                <td>${escapeHtml(user.name)}</td>
                <td><span class="badge badge-role">${escapeHtml(user.rate_category)}</span></td>
                <td>
                    <button class="btn btn-small" data-action="edit-user-rate" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(user.email)}" data-category="${escapeHtml(user.rate_category)}">Change</button>
                    <button class="btn btn-small" data-action="reset-user-rate" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(user.email)}">Automatic</button>
                </td>
            </tr>`).join('');
    } catch (error) {
        setCount('overrides', null);
        tbody.innerHTML = '<tr><td colspan="4" class="empty">Failed to load users</td></tr>';
    }
}

let _rateModalUserId = null;

async function openUserRate(userId, account, current) {
    let categories;
    try {
        categories = await fetchJson('/api/admin/rate-categories');
    } catch (error) {
        alert('Loading the categories failed: ' + error.message);
        return;
    }
    _rateModalUserId = userId;
    document.getElementById('rateModalAccount').textContent = account;
    const select = document.getElementById('rateModalCategory');
    select.innerHTML = '<option value="">Automatic (by email domain)</option>' +
        categories.map(category => `<option value="${escapeHtml(category.name)}">${escapeHtml(category.name)}${category.description ? ` – ${escapeHtml(category.description)}` : ''}</option>`).join('');
    select.value = current || '';
    document.getElementById('rateModal').style.display = 'flex';
}

function closeUserRate() {
    document.getElementById('rateModal').style.display = 'none';
    _rateModalUserId = null;
}

async function saveUserRate(userId, category) {
    const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}/rate-category`, {
        method: 'PUT',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify({category: category || null}),
    });
    if (!response.ok) {
        alert('Setting the category failed: ' + await errorMessage(response));
        return false;
    }
    if (document.getElementById('users-tab').classList.contains('active')) loadUsers(usersPage);
    else loadRates();
    return true;
}

async function submitUserRate() {
    if (!_rateModalUserId) return;
    if (await saveUserRate(_rateModalUserId, document.getElementById('rateModalCategory').value)) closeUserRate();
}

async function resetUserRate(userId, account) {
    if (!confirm(`Let the category of ${account} follow from their email domain again?`)) return;
    await saveUserRate(userId, null);
}

registerActions({
    'edit-category': (el) => editCategory(JSON.parse(el.dataset.category)),
    'delete-category': (el) => deleteCategory(el.dataset.id, el.dataset.name, el.dataset.users),
    'cancel-category-edit': () => cancelCategoryEdit(),
    'edit-user-rate': (el) => openUserRate(el.dataset.id, el.dataset.account, el.dataset.category),
    'reset-user-rate': (el) => resetUserRate(el.dataset.id, el.dataset.account),
    'submit-user-rate': () => submitUserRate(),
    'close-user-rate': () => closeUserRate(),
});

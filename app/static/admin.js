const COURSES_ENABLED = document.querySelector('meta[name="courses-enabled"]')?.content === 'true';

let usersPage = 1;

const toLocalDateTime = isoDateTime;
const toLocalDate = isoDate;

document.querySelectorAll('.datetime').forEach(el => {
    const utc = el.dataset.utc;
    if (utc) el.textContent = toLocalDateTime(utc);
});
document.querySelectorAll('.datetime-date').forEach(el => {
    const utc = el.dataset.utc;
    if (utc) el.textContent = toLocalDate(utc);
});

// Paging controls show only when there is more than one page.
function setPager(name, page, hasMore) {
    const previous = document.getElementById(name + 'Previous');
    previous.disabled = page <= 1;
    document.getElementById(name + 'Next').disabled = !hasMore;
    previous.parentElement.hidden = page <= 1 && !hasMore;
}

// The number of items on all pages, next to the list's heading.
function setCount(name, total, searched = false) {
    document.getElementById(name + 'Count').textContent =
        total === null ? '' : `(${total}${searched ? ' matching' : ''})`;
}

function switchTab(tab) {
    const tabName = tab.dataset.tab;
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
    
    tab.classList.add('active');
    document.getElementById(tabName + '-tab').classList.add('active');
    
    if (tabName === 'users') {
        loadUsers();
    }
    if (tabName === 'courses') {
        loadCourses();
    }
    if (tabName === 'roles') {
        loadRoles();
    }
    if (tabName === 'rates') {
        loadRates();
    }
    if (tabName === 'applications') {
        loadApplications();
    }
    if (tabName === 'email') {
        loadMailPreferences();
    }
}

async function loadMailPreferences() {
    const box = document.getElementById('mailPreferencesChoices');
    document.getElementById('mailPreferencesStatus').textContent = '';
    try {
        const response = await fetch('/api/admin/mail-preferences');
        if (!response.ok) throw new Error('Loading failed');
        const preferences = await response.json();
        box.innerHTML = preferences.map(p => `
            <label style="display: block; margin: 0.4rem 0;">
                <input type="checkbox" name="mailCategory" value="${escapeHtml(p.category)}" ${p.enabled ? 'checked' : ''}>
                ${escapeHtml(p.label)}
            </label>`).join('');
    } catch (e) {
        box.innerHTML = '<p class="empty">Failed to load email preferences</p>';
    }
}

document.getElementById('mailPreferencesForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const status = document.getElementById('mailPreferencesStatus');
    const enabled = [...document.querySelectorAll('input[name="mailCategory"]:checked')].map(el => el.value);
    try {
        const response = await fetch('/api/admin/mail-preferences', {
            method: 'PUT',
            headers: csrfHeaders({'Content-Type': 'application/json'}),
            body: JSON.stringify({enabled}),
        });
        status.textContent = response.ok ? 'Saved' : 'Failed to save: ' + await errorMessage(response);
    } catch (e) {
        status.textContent = 'Failed to save: ' + e.message;
    }
});

// Confirmations name the account by what identifies it: the OAuth subject
// (a provider email may be unverified and shared) or the local email.
function describeAccount(user) {
    if (user.is_course_user) return `${user.email}, course user`;
    return user.unity_id
        ? `${user.name} <${user.email}>, OAuth subject ${user.unity_id}`
        : `${user.name} <${user.email}>, local account`;
}

async function loadUsers(page = 1) {
    const tbody = document.getElementById('usersTableBody');
    try {
        const params = new URLSearchParams({page, page_size: 100});
        const search = document.getElementById('userSearch').value.trim();
        if (search) params.set('q', search);
        const response = await fetch(`/api/admin/users?${params}`);
        if (!response.ok) throw new Error('User listing failed');
        const users = await response.json();
        usersPage = page;
        setPager('users', page, response.headers.get('X-Has-More') === 'true');
        setCount('users', response.headers.get('X-Total-Count'), Boolean(search));
        document.getElementById('usersPage').textContent = `Page ${page}`;
        
        if (users.length === 0) {
            tbody.innerHTML = `<tr><td colspan="7" class="empty">${search ? 'No users match' : 'No users'}</td></tr>`;
            return;
        }
        
        tbody.innerHTML = users.map(user => `
            <tr>
                <td>${escapeHtml(user.email)}</td>
                <td>${escapeHtml(user.name)}</td>
                <td>
                    ${user.is_course_user ? '<span class="badge badge-course" title="Created by a course invitation; cannot sign in">Course</span>' : ''}
                    ${user.has_password ? '<span class="badge badge-local">Local</span>' : ''}
                    ${user.unity_id
                        ? `<span class="badge badge-oauth">OAuth</span><code class="subject" title="OAuth subject">${escapeHtml(user.unity_id)}</code>`
                        : ''}
                </td>
                <td>
                    ${user.roles.map(role => `<span class="badge ${role === 'admin' ? 'badge-admin' : 'badge-role'}">${escapeHtml(role)}</span>`).join('')}
                    ${user.teacher_requested_at && !user.can_teach
                        ? `<span class="badge badge-pending" title="Requested ${escapeHtml(isoDateTime(user.teacher_requested_at))}">Teacher requested</span>${describeRequestedCourse(user.teacher_request_course)}`
                        : ''}
                    ${user.teacher_until ? `<div class="muted">Teacher until ${escapeHtml(isoDate(user.teacher_until))}</div>` : ''}
                    ${user.roles.length === 0 && !user.teacher_requested_at ? '<span style="color:#999;">none</span>' : ''}
                </td>
                <td>${rateBadge(user)}</td>
                <td>${isoDateTime(user.created_at)}</td>
                <td>
                    <button class="btn btn-small" data-action="edit-user-rate" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-category="${escapeHtml(user.rate_automatic ? '' : user.rate_category || '')}">Rate</button>
                    ${user.has_password
                        ? `<button class="btn btn-small" data-action="reset-password" data-id="${escapeHtml(user.id)}">Reset Password</button>`
                        : ''}
                    ${user.is_course_user ? '' : `<button class="btn btn-small" data-action="edit-user-roles" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-roles="${escapeHtml(JSON.stringify(user.roles))}">Edit Roles</button>
                    <button class="btn btn-small" data-action="toggle-admin" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-admin="${user.is_admin}">${user.is_admin ? 'Remove Admin' : 'Make Admin'}</button>
                    ${user.is_teacher
                        ? `<button class="btn btn-small" data-action="remove-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Remove Teacher</button>`
                        : user.teacher_requested_at || !COURSES_ENABLED ? '' : `<button class="btn btn-small" data-action="make-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Make Teacher</button>`}
                    ${user.teacher_requested_at && user.teacher_request_course ? `<button class="btn btn-small btn-success" data-action="approve-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-course="${escapeHtml(JSON.stringify(user.teacher_request_course))}">Review request</button>` : ''}
                    ${user.teacher_requested_at && !user.teacher_request_course ? `<button class="btn btn-small" data-action="decline-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Deny</button>` : ''}`}
                    <button class="btn btn-small btn-danger" data-action="revoke-credentials" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Revoke All Credentials</button>
                    <button class="btn btn-small btn-danger" data-action="delete-user" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Delete</button>
                </td>
            </tr>
        `).join('');
    } catch (e) {
        setCount('users', null);
        tbody.innerHTML = '<tr><td colspan="7" class="empty">Failed to load users</td></tr>';
    }
}

document.getElementById('createUserForm')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const email = document.getElementById('userEmail').value;
    const name = document.getElementById('userName').value;
    const password = document.getElementById('userPassword').value;
    const isAdmin = document.getElementById('userIsAdmin').checked;
    
    try {
        const response = await fetch('/api/admin/users', {
            method: 'POST',
            headers: csrfHeaders({'Content-Type': 'application/json'}),
            body: JSON.stringify({email, name, password, is_admin: isAdmin})
        });
        
        if (response.ok) {
            alert('User created successfully');
            document.getElementById('createUserForm').reset();
            loadUsers();
        } else {
            alert('Failed to create user: ' + await errorMessage(response));
        }
    } catch (e) {
        alert('Failed to create user: ' + e.message);
    }
});


// Password reset modal: hidden input with eye-icon toggle
let _passwordModalUserId = null;

function openPasswordModal(userId) {
    _passwordModalUserId = userId;
    document.getElementById('passwordModal').style.display = 'block';
    const input = document.getElementById('newPasswordInput');
    input.value = '';
    setTimeout(() => input.focus(), 50);
}

function closePasswordModal() {
    document.getElementById('passwordModal').style.display = 'none';
    _passwordModalUserId = null;
    document.getElementById('newPasswordInput').value = '';
    document.getElementById('newPasswordInput').type = 'password';
    document.getElementById('passwordEye').textContent = '👁';
}

function togglePasswordVisibility() {
    const input = document.getElementById('newPasswordInput');
    const eye = document.getElementById('passwordEye');
    if (input.type === 'password') {
        input.type = 'text';
        eye.textContent = '🙈';
    } else {
        input.type = 'password';
        eye.textContent = '👁';
    }
}

async function submitPasswordReset() {
    if (!_passwordModalUserId) return;
    const newPassword = document.getElementById('newPasswordInput').value;
    if (Array.from(newPassword).length < 15 || new TextEncoder().encode(newPassword).length > 72) {
        alert('Use at least 15 characters and at most 72 UTF-8 bytes.');
        return;
    }

    try {
        const response = await fetch(`/api/admin/users/${_passwordModalUserId}`, {
            method: 'PATCH',
            headers: csrfHeaders({'Content-Type': 'application/json'}),
            body: JSON.stringify({password: newPassword})
        });

        if (response.ok) {
            closePasswordModal();
            loadUsers(usersPage);
        } else {
            alert('Failed to reset password: ' + await errorMessage(response));
        }
    } catch (e) {
        alert('Failed to reset password: ' + e.message);
    }
}

// Role changes end the user's sessions, including one's own.
async function toggleAdmin(userId, account, isAdmin) {
    const question = isAdmin
        ? `Remove administrator rights from ${account}?`
        : `Grant administrator rights to ${account}?`;
    if (!confirm(question + ' Their current sessions will be signed out.')) return;
    try {
        const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}`, {
            method: 'PATCH',
            headers: csrfHeaders({'Content-Type': 'application/json'}),
            body: JSON.stringify({is_admin: !isAdmin}),
        });
        if (!response.ok) throw new Error(await errorMessage(response));
        const self = document.querySelector('meta[name="current-user-id"]').content;
        if (userId === self) {
            window.location.href = '/';
            return;
        }
        loadUsers(usersPage);
    } catch (error) {
        alert('Role change failed: ' + error.message);
    }
}

async function revokeCredentials(userId, account) {
    if (!confirm(`Revoke all API tokens and browser sessions of ${account}?`)) return;
    try {
        const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}/revoke-credentials`, {
            method: 'POST', headers: csrfHeaders(),
        });
        if (!response.ok) throw new Error('Revocation failed');
        location.reload();
    } catch {
        alert('Credential revocation could not be completed. Please retry.');
    }
}

async function restoreOAuthAccount() {
    const email = (prompt('Email of the deleted account (the address it had when it was deleted):') || '').trim();
    if (!email || !confirm(`Allow the deleted account with ${email} to sign in again? It starts as a new, empty account.`)) return;
    try {
        const response = await fetch('/api/admin/users/restore-oauth', {
            method: 'POST', headers: csrfHeaders({'Content-Type': 'application/json'}),
            body: JSON.stringify({email}),
        });
        if (!response.ok) throw new Error(await errorMessage(response));
        const result = await response.json();
        alert(result.deletions_lifted > 1
            ? `${result.deletions_lifted} deleted accounts with this email may sign in again.`
            : 'The account may sign in again.');
        loadUsers();
    } catch (error) {
        alert('Restoring the account failed: ' + error.message);
    }
}

async function deleteUser(userId, account) {
    if (!confirm(`Delete ${account}? This cannot be undone.`)) return;
    
    try {
        const response = await fetch(`/api/admin/users/${userId}`, {
            method: 'DELETE',
            headers: csrfHeaders()
        });
        
        if (response.ok) {
            alert('User deleted');
            loadUsers(usersPage);
        } else {
            alert('Failed to delete user: ' + await errorMessage(response));
        }
    } catch (e) {
        alert('Failed to delete user');
    }
}

async function revokeToken(tokenId) {
    if (!confirm('Are you sure you want to revoke this token?')) return;
    
    const response = await fetch(`/api/admin/tokens/${tokenId}`, {
        method: 'DELETE',
        headers: csrfHeaders()
    });
    
    if (response.ok) {
        location.reload();
    } else {
        alert('Failed to revoke token');
    }
}

async function deleteToken(tokenId) {
    if (!confirm('Are you sure you want to permanently delete this token? This cannot be undone.')) return;
    
    const response = await fetch(`/api/admin/tokens/${tokenId}/permanent`, {
        method: 'DELETE',
        headers: csrfHeaders()
    });
    
    if (response.ok) {
        location.reload();
    } else {
        alert('Failed to delete token');
    }
}

async function deleteRevokedTokens() {
    if (!confirm('Are you sure you want to delete all revoked tokens? This cannot be undone.')) return;
    
    const response = await fetch('/api/admin/tokens/revoked', {
        method: 'DELETE',
        headers: csrfHeaders()
    });
    
    if (response.ok) {
        location.reload();
    } else {
        alert('Failed to delete revoked tokens');
    }
}

async function takeOverApplication(applicationId, name) {
    if (!confirm(`Become an owner of "${name}"? You can then add owners from your dashboard.`)) return;
    const response = await fetch(`/api/admin/applications/${encodeURIComponent(applicationId)}/take-over`, {
        method: 'POST', headers: csrfHeaders(),
    });
    if (response.ok) {
        location.reload();
    } else {
        alert(`Failed to take over application: ${await errorMessage(response)}`);
    }
}

async function deleteOrphanedApplication(applicationId, name) {
    if (!confirm(`Delete "${name}" and all its tokens? Services using them stop working. This cannot be undone.`)) return;
    const response = await fetch(`/api/admin/applications/${encodeURIComponent(applicationId)}`, {
        method: 'DELETE', headers: csrfHeaders(),
    });
    if (response.ok) {
        location.reload();
    } else {
        alert(`Failed to delete application: ${await errorMessage(response)}`);
    }
}

async function removeTeacher(userId, account) {
    if (!confirm(`Remove teacher rights from ${account}? Their running course is closed and its tokens revoked.`)) return;
    const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}`, {
        method: 'PATCH',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify({is_teacher: false}),
    });
    if (!response.ok) alert('Teacher change failed: ' + await errorMessage(response));
    loadUsers(usersPage);
}

// One review dialog for courses and teacher roles:
//   make    - Make Teacher: the admin describes a new course
//   request - a teacher-role request: approve (quota may change) or deny
//   quota   - a course's quota: approve, change, or reject a pending one
let _teacherModal = null;
const _courses = new Map();

function setTeacherField(id, value, editable) {
    const input = document.getElementById(id);
    input.value = value ?? '';
    input.disabled = !editable;
}

function lastDayOf(course) {
    return new Date(new Date(course.ends_at).getTime() - 86400000).toISOString().slice(0, 10);
}

const MODAL_TEXT = {
    make: {title: 'Make Teacher', submit: 'Make Teacher', reject: null},
    request: {title: 'Teacher-role request', submit: 'Approve', reject: 'Deny'},
    quota: {title: 'Course quota', submit: 'Approve quota', reject: 'Reject quota'},
};

function openTeacherModal({mode, userId = null, courseId = null, account = '', course = null,
                           studentLimit = null, courseLimit = null, rateK = null, canReject = false,
                           canApprove = true}) {
    _teacherModal = {mode, userId, courseId};
    const text = MODAL_TEXT[mode];
    document.getElementById('teacherModalTitle').textContent = text.title;
    document.getElementById('teacherModalSubmit').textContent =
        mode === 'quota' && !canReject ? 'Change quota' : text.submit;
    document.getElementById('teacherModalSubmit').hidden = !canApprove;
    document.getElementById('teacherModalAccount').textContent = account;
    document.getElementById('teacherModalRoleNote').hidden = mode === 'quota';
    const reject = document.getElementById('teacherModalReject');
    reject.hidden = !canReject;
    reject.textContent = text.reject || '';
    document.getElementById('teacherNoteGroup').hidden = !canReject;
    document.getElementById('teacherNote').value = '';
    document.getElementById('teacherModalError').hidden = true;
    const editable = mode === 'make';
    setTeacherField('teacherCourseName', course?.name, editable);
    setTeacherField('teacherCourseDescription', course?.description, editable);
    setTeacherField('teacherCourseUrl', course?.url, editable);
    setTeacherField('teacherCourseStarts', course?.starts_at.slice(0, 10), editable);
    setTeacherField('teacherCourseEnds', course ? lastDayOf(course) : '', editable);
    setTeacherField('teacherCourseSeats', course?.max_seats, editable);
    setTeacherField('teacherStudentLimit', studentLimit, true);
    setTeacherField('teacherCourseLimit', courseLimit, true);
    setTeacherField('teacherRateK', rateK, true);
    for (const id of ['teacherCourseName', 'teacherCourseDescription', 'teacherCourseUrl', 'teacherCourseStarts', 'teacherCourseEnds', 'teacherCourseSeats',
                      'teacherStudentLimit', 'teacherCourseLimit', 'teacherRateK']) {
        document.getElementById(id).closest('.form-group').hidden = !canApprove;
    }
    document.getElementById('teacherModal').style.display = 'flex';
}

function closeTeacherModal() {
    document.getElementById('teacherModal').style.display = 'none';
    _teacherModal = null;
}

function numberOrNull(id) {
    const value = document.getElementById(id).value;
    return value === '' ? null : Number(value);
}

function reloadAfterReview() {
    loadUsers(usersPage);
    loadCourses(coursesPage);
}

async function sendReview(url, body) {
    const response = await fetch(url, {
        method: 'POST',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify(body),
    });
    if (!response.ok) {
        const error = document.getElementById('teacherModalError');
        error.textContent = await errorMessage(response);
        error.hidden = false;
        return;
    }
    closeTeacherModal();
    reloadAfterReview();
}

document.getElementById('teacherForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!_teacherModal) return;
    const {mode, userId, courseId} = _teacherModal;
    const body = {
        student_limit: numberOrNull('teacherStudentLimit'),
        course_limit: numberOrNull('teacherCourseLimit'),
    };
    const rateK = numberOrNull('teacherRateK');
    if (rateK !== null) body.rate_k = rateK;
    if (mode === 'make') {
        Object.assign(body, {
            name: document.getElementById('teacherCourseName').value,
            description: document.getElementById('teacherCourseDescription').value,
            url: document.getElementById('teacherCourseUrl').value || null,
            starts_on: document.getElementById('teacherCourseStarts').value,
            ends_on: document.getElementById('teacherCourseEnds').value,
            max_seats: Number(document.getElementById('teacherCourseSeats').value),
        });
        await sendReview(`/api/admin/users/${encodeURIComponent(userId)}/teacher`, body);
    } else if (mode === 'request') {
        await sendReview(`/api/admin/users/${encodeURIComponent(userId)}/teacher-request/approve`, body);
    } else {
        await sendReview(`/api/admin/courses/${encodeURIComponent(courseId)}/quota/approve`, body);
    }
});

async function rejectFromModal() {
    if (!_teacherModal) return;
    const {mode, userId, courseId} = _teacherModal;
    const note = document.getElementById('teacherNote').value.trim();
    if (mode === 'request') {
        await sendReview(`/api/admin/users/${encodeURIComponent(userId)}/teacher-request/deny`, {note: note || null});
        return;
    }
    if (!note) {
        const error = document.getElementById('teacherModalError');
        error.textContent = 'Give a reason; the teacher sees it.';
        error.hidden = false;
        return;
    }
    await sendReview(`/api/admin/courses/${encodeURIComponent(courseId)}/quota/reject`, {note});
}

function openRequestReview(userId, account, course) {
    openTeacherModal({
        mode: 'request', userId, account, course, canReject: true,
        studentLimit: course.requested_student_limit, courseLimit: course.requested_course_limit,
    });
}

function openCourseReview(courseId) {
    const course = _courses.get(courseId);
    if (!course) return;
    const teacher = course.teacher_email ? `${course.teacher_name} <${course.teacher_email}>` : '';
    if (course.quota_status === 'teacher_request') {
        openRequestReview(course.teacher_id, teacher, course);
        return;
    }
    const approved = course.quota_status === 'approved';
    openTeacherModal({
        mode: 'quota', courseId, account: teacher, course, canReject: course.quota_status === 'pending',
        studentLimit: approved ? course.student_limit : course.requested_student_limit,
        courseLimit: approved ? course.course_limit : course.requested_course_limit,
        rateK: course.rate_k,
    });
}

function courseAbout(course) {
    const link = course.url ? ` <a href="${escapeHtml(course.url)}" target="_blank" rel="noopener noreferrer">Course page</a>` : '';
    return course.description || link
        ? `<div class="muted" style="white-space:pre-wrap">${escapeHtml(course.description || '')}${link}</div>` : '';
}

function describeRequestedCourse(course) {
    if (!course) return '';
    const last = new Date(new Date(course.ends_at).getTime() - 86400000).toISOString().slice(0, 10);
    const limit = value => value == null ? 'no limit' : Number(value).toLocaleString();
    return `<div class="muted">"${escapeHtml(course.name)}", ${escapeHtml(course.starts_at.slice(0, 10))} to ${escapeHtml(last)},
        ${course.max_seats} seats; per student ${escapeHtml(limit(course.requested_student_limit))},
        per course ${escapeHtml(limit(course.requested_course_limit))}</div>${courseAbout(course)}`;
}

function openLegacyRequest(userId, account) {
    // A request from before requests named a course: it can only be denied.
    openTeacherModal({mode: 'request', userId, account: `${account} (request names no course)`,
                      canReject: true, canApprove: false});
}

// Roles: the built-in admin and teacher, and those administrators define.
async function fetchRoles() {
    const response = await fetch('/api/admin/roles');
    if (!response.ok) throw new Error(await errorMessage(response));
    return response.json();
}

function grantsText(role) {
    const grants = [];
    if (role.grants_admin) grants.push('administration');
    if (role.grants_teaching) grants.push('teaching');
    return grants.length ? grants.join(', ') : 'label only';
}

function modelsText(role) {
    const patterns = escapeHtml((role.model_patterns || []).join(', '));
    if (role.model_access === 'allow') return `only ${patterns}`;
    if (role.model_access === 'deny') return `all except ${patterns}`;
    return '<span style="color:#999;">all</span>';
}

function lines(id) {
    return document.getElementById(id).value.split('\n').map(line => line.trim()).filter(Boolean);
}

async function loadRoles() {
    const tbody = document.getElementById('rolesTableBody');
    try {
        const roles = await fetchRoles();
        setCount('roles', roles.length);
        tbody.innerHTML = roles.map(role => `
            <tr>
                <td><span class="badge ${role.name === 'admin' ? 'badge-admin' : 'badge-role'}">${escapeHtml(role.name)}</span>${role.builtin ? ' <small>built-in</small>' : ''}</td>
                <td>${escapeHtml(role.description || '')}</td>
                <td>${grantsText(role)}</td>
                <td>${modelsText(role)}</td>
                <td>${escapeHtml((role.domains || []).join(', '))}</td>
                <td>${role.user_count}</td>
                <td>${role.builtin ? '' : `
                    <button class="btn btn-small" data-action="edit-role" data-role="${escapeHtml(JSON.stringify(role))}">Edit</button>
                    <button class="btn btn-small btn-danger" data-action="delete-role" data-id="${escapeHtml(role.id)}" data-name="${escapeHtml(role.name)}" data-users="${role.user_count}">Delete</button>`}
                </td>
            </tr>
        `).join('');
    } catch (error) {
        setCount('roles', null);
        tbody.innerHTML = '<tr><td colspan="7" class="empty">Failed to load roles</td></tr>';
    }
}

function editRole(role) {
    document.getElementById('roleId').value = role.id;
    document.getElementById('roleName').value = role.name;
    document.getElementById('roleDescription').value = role.description || '';
    document.getElementById('roleGrantsAdmin').checked = role.grants_admin;
    document.getElementById('roleGrantsTeaching').checked = role.grants_teaching;
    document.getElementById('roleModelAccess').value = role.model_access || 'all';
    document.getElementById('roleModelPatterns').value = (role.model_patterns || []).join('\n');
    document.getElementById('roleDomains').value = (role.domains || []).join('\n');
    document.getElementById('roleFormTitle').textContent = `Edit Role ${role.name}`;
    document.getElementById('roleSubmit').textContent = 'Save Role';
    document.getElementById('roleCancel').style.display = '';
    document.getElementById('roleName').focus();
}

function cancelRoleEdit() {
    document.getElementById('roleForm').reset();
    document.getElementById('roleId').value = '';
    document.getElementById('roleFormTitle').textContent = 'Create Role';
    document.getElementById('roleSubmit').textContent = 'Create Role';
    document.getElementById('roleCancel').style.display = 'none';
}

document.getElementById('roleForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const id = document.getElementById('roleId').value;
    const body = {
        name: document.getElementById('roleName').value.trim(),
        description: document.getElementById('roleDescription').value.trim(),
        grants_admin: document.getElementById('roleGrantsAdmin').checked,
        grants_teaching: document.getElementById('roleGrantsTeaching').checked,
        model_access: document.getElementById('roleModelAccess').value,
        model_patterns: lines('roleModelPatterns'),
        domains: lines('roleDomains'),
    };
    if (id && !confirm(`Save role ${body.name}? Changes apply to everyone holding it; sessions end if administration changes, and courses close if teaching is removed.`)) return;
    const response = await fetch(id ? `/api/admin/roles/${encodeURIComponent(id)}` : '/api/admin/roles', {
        method: id ? 'PATCH' : 'POST',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify(body),
    });
    if (!response.ok) {
        alert('Saving the role failed: ' + await errorMessage(response));
        return;
    }
    cancelRoleEdit();
    loadRoles();
});

async function deleteRole(roleId, name, users) {
    const holders = users === '0' ? '' : ` ${users} user(s) lose it and what it grants.`;
    if (!confirm(`Delete role ${name}?${holders}`)) return;
    const response = await fetch(`/api/admin/roles/${encodeURIComponent(roleId)}`, {
        method: 'DELETE',
        headers: csrfHeaders(),
    });
    if (!response.ok) alert('Deleting the role failed: ' + await errorMessage(response));
    loadRoles();
}

let _rolesModalUserId = null;

async function openUserRoles(userId, account, held) {
    let roles;
    try {
        roles = await fetchRoles();
    } catch (error) {
        alert('Failed to load roles: ' + error.message);
        return;
    }
    _rolesModalUserId = userId;
    document.getElementById('rolesModalAccount').textContent = account;
    document.getElementById('rolesModalChoices').innerHTML = roles.map(role => `
        <label class="role-choice">
            <input type="checkbox" value="${escapeHtml(role.name)}" ${held.includes(role.name) ? 'checked' : ''}
                ${role.name === 'teacher' && !held.includes('teacher') ? 'disabled title="Given for a course: use Make Teacher"' : ''}>
            <span class="badge ${role.name === 'admin' ? 'badge-admin' : 'badge-role'}">${escapeHtml(role.name)}</span>
            <small>${escapeHtml(grantsText(role))}${role.description ? ' — ' + escapeHtml(role.description) : ''}</small>
        </label>
    `).join('');
    document.getElementById('rolesModal').style.display = 'flex';
}

function closeUserRoles() {
    document.getElementById('rolesModal').style.display = 'none';
    _rolesModalUserId = null;
}

async function submitUserRoles() {
    const userId = _rolesModalUserId;
    if (!userId) return;
    const roles = [...document.querySelectorAll('#rolesModalChoices input:checked')].map(input => input.value);
    const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}/roles`, {
        method: 'PUT',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify({roles}),
    });
    if (!response.ok) {
        alert('Role change failed: ' + await errorMessage(response));
        return;
    }
    closeUserRoles();
    const self = document.querySelector('meta[name="current-user-id"]').content;
    const updated = await response.json();
    if (userId === self && !updated.can_administer) {
        window.location.href = '/';
        return;
    }
    loadUsers(usersPage);
}

let coursesPage = 1;

async function loadCourses(page = 1) {
    const tbody = document.getElementById('coursesTableBody');
    try {
        const response = await fetch(`/api/admin/courses?page=${page}&page_size=100`);
        if (!response.ok) throw new Error(await errorMessage(response));
        const courses = await response.json();
        coursesPage = page;
        setPager('courses', page, response.headers.get('X-Has-More') === 'true');
        setCount('courses', response.headers.get('X-Total-Count'));
        if (courses.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="empty">No courses</td></tr>';
            return;
        }
        _courses.clear();
        courses.forEach(course => _courses.set(course.id, course));
        tbody.innerHTML = courses.map(course => `
            <tr>
                <td>${escapeHtml(course.name)}${courseAbout(course)}</td>
                <td>${course.teacher_email ? `${escapeHtml(course.teacher_name)} &lt;${escapeHtml(course.teacher_email)}&gt;` : '<span class="muted">deleted</span>'}</td>
                <td>${isoDateUtc(course.starts_at)} – ${isoDateUtc(new Date(new Date(course.ends_at) - 1))} (UTC)</td>
                <td>${course.seats_claimed} / ${course.max_seats}</td>
                <td>${adminQuotaText(course)}</td>
                <td>${course.suspended_at ? `Closed: ${escapeHtml(course.suspended_reason || '')}` : (course.active ? 'Active' : 'Ended')}</td>
                <td>${course.active ? `<button class="btn btn-small${course.quota_status === 'approved' ? '' : ' btn-success'}" data-action="review-course" data-id="${escapeHtml(course.id)}">${
                        course.quota_status === 'teacher_request' ? 'Review request'
                        : course.quota_status === 'approved' ? 'Change quota' : 'Review quota'}</button>` : ''}
                    <button class="btn btn-small" data-action="course-invitations" data-id="${escapeHtml(course.id)}">Students</button>
                    ${course.active
                    ? `<button class="btn btn-small btn-danger" data-action="suspend-course" data-id="${escapeHtml(course.id)}" data-name="${escapeHtml(course.name)}">Suspend</button>`
                    : ''}
                    <button class="btn btn-small btn-danger" data-action="delete-course" data-id="${escapeHtml(course.id)}" data-name="${escapeHtml(course.name)}" data-active="${course.active}">Delete</button></td>
            </tr>
            <tr id="course-invitations-${escapeHtml(course.id)}" hidden><td colspan="7"></td></tr>`).join('');
    } catch (e) {
        setCount('courses', null);
        tbody.innerHTML = '<tr><td colspan="7" class="empty">Failed to load courses</td></tr>';
    }
}

async function deleteCourse(courseId, name, active) {
    const warning = active ? ' It is still running: its students\' tokens stop working at once.' : '';
    if (!confirm(`Delete "${name}" with its tokens, students and invitations?${warning} This cannot be undone.`)) return;
    const response = await fetch(`/api/admin/courses/${encodeURIComponent(courseId)}`, {
        method: 'DELETE', headers: csrfHeaders(),
    });
    if (!response.ok) alert(`Failed to delete course: ${await errorMessage(response)}`);
    loadCourses(coursesPage);
}

async function toggleCourseInvitations(courseId) {
    const row = document.getElementById(`course-invitations-${courseId}`);
    row.hidden = !row.hidden;
    if (row.hidden) return;
    const cell = row.querySelector('td');
    const [seatsResponse, response] = await Promise.all([
        fetch(`/api/admin/courses/${encodeURIComponent(courseId)}/seats`),
        fetch(`/api/admin/courses/${encodeURIComponent(courseId)}/invitations`),
    ]);
    if (!response.ok || !seatsResponse.ok) {
        cell.textContent = `Failed to load students: ${await errorMessage(response.ok ? seatsResponse : response)}`;
        return;
    }
    const seats = await seatsResponse.json();
    const invitations = await response.json();
    const students = seats.length === 0 ? '<p class="muted">Nobody has joined yet.</p>' : `
        <h4>Students <span class="count">(${seats.length})</span></h4>
        <table><thead><tr><th>Student</th><th>Joined</th><th>Via</th><th>Token</th><th>Last used</th><th>Uses</th></tr></thead><tbody>
        ${seats.map(seat => `
            <tr>
                <td>${escapeHtml(seat.student_name)} &lt;${escapeHtml(seat.student_email)}&gt;
                    ${seat.course_user ? '<span class="badge badge-course">Course</span>' : ''}</td>
                <td>${toLocalDateTime(seat.claimed_at)}</td>
                <td>${seat.joined_via === 'invitation' ? 'invitation' : 'shared link'}</td>
                <td>${escapeHtml(seat.token_status)}</td>
                <td>${seat.last_used_at ? toLocalDateTime(seat.last_used_at) : 'Never'}</td>
                <td>${seat.use_count}</td>
            </tr>`).join('')}
        </tbody></table>`;
    cell.innerHTML = students + (invitations.length === 0 ? '' : `<h4>Invitations <span class="count">(${invitations.length})</span></h4>`) + (invitations.length === 0 ? '' : `
        <table><thead><tr><th>Address</th><th>State</th><th>Token</th><th>Uses</th><th>Link (testing)</th></tr></thead><tbody>
        ${invitations.map(invitation => `
            <tr>
                <td>${escapeHtml(invitation.email)}${invitation.claimed_by_name ? ` (${escapeHtml(invitation.claimed_by_name)})` : ''}</td>
                <td>${invitation.status === 'deleted' ? 'account deleted' : escapeHtml(invitation.status)}${invitation.delivery_failed ? ' (not delivered)' : ''}</td>
                <td>${escapeHtml(invitation.token_status || '')}</td>
                <td>${invitation.use_count}</td>
                <td>${invitation.link ? `<a href="${escapeHtml(invitation.link)}" target="_blank" rel="noopener noreferrer">${escapeHtml(invitation.link)}</a>` : ''}</td>
            </tr>`).join('')}
        </tbody></table>`);
}

function quotaLimit(value) {
    return value === null || value === undefined ? 'no limit' : Number(value).toLocaleString();
}

function adminQuotaText(course) {
    const requested = `requested ${quotaLimit(course.requested_student_limit)} / student, ${quotaLimit(course.requested_course_limit)} / course`;
    if (course.quota_status === 'approved') {
        return `Approved: ${quotaLimit(course.student_limit)} / student, ${quotaLimit(course.course_limit)} / course, rateK ${course.rate_k ?? '–'}`;
    }
    if (course.quota_status === 'rejected') {
        return `Rejected${course.quota_review_note ? `: ${escapeHtml(course.quota_review_note)}` : ''}<br><span class="muted">${requested}</span>`;
    }
    return `<strong>Pending</strong><br><span class="muted">${requested}</span>`;
}

async function suspendCourse(courseId, name) {
    if (!confirm(`Suspend "${name}" and revoke all its tokens? This cannot be undone.`)) return;
    const response = await fetch(`/api/admin/courses/${encodeURIComponent(courseId)}/suspend`, {
        method: 'POST', headers: csrfHeaders(),
    });
    if (!response.ok) alert(`Failed to suspend course: ${await errorMessage(response)}`);
    loadCourses(coursesPage);
}

let applicationsPage = 1;

async function loadApplications(page = 1) {
    const tbody = document.getElementById('applicationsTableBody');
    try {
        const params = new URLSearchParams({page, page_size: 100});
        const search = document.getElementById('applicationSearch').value.trim();
        if (search) params.set('q', search);
        const response = await fetch(`/api/admin/applications?${params}`);
        if (!response.ok) throw new Error(await errorMessage(response));
        const applications = await response.json();
        applicationsPage = page;
        setPager('applications', page, response.headers.get('X-Has-More') === 'true');
        setCount('applications', response.headers.get('X-Total-Count'), Boolean(search));
        if (applications.length === 0) {
            tbody.innerHTML = `<tr><td colspan="7" class="empty">${search ? 'No applications match' : 'No applications'}</td></tr>`;
            return;
        }
        tbody.innerHTML = applications.map(application => `
            <tr>
                <td>${escapeHtml(application.name)}${application.description ? `<br><span class="muted">${escapeHtml(application.description)}</span>` : ''}</td>
                <td>${application.orphaned_at
                    ? `<strong>No owner</strong> since ${toLocalDate(application.orphaned_at)}`
                    : application.owners.map(escapeHtml).join('<br>')}</td>
                <td>${application.members}</td>
                <td>${application.tokens} (${application.active_tokens})</td>
                <td>${application.rate_category
                    ? `<span class="badge badge-role">${escapeHtml(application.rate_category)}</span>`
                    : '<span class="muted">inherits</span>'}</td>
                <td>${toLocalDate(application.created_at)}</td>
                <td>
                    <button class="btn btn-small" data-action="edit-application-rate" data-id="${escapeHtml(application.id)}" data-name="${escapeHtml(application.name)}" data-category="${escapeHtml(application.rate_category || '')}">Rate</button>
                    ${application.orphaned_at ? `
                    <button class="btn btn-small" data-action="take-over-application" data-id="${escapeHtml(application.id)}" data-name="${escapeHtml(application.name)}">Take over</button>
                    <button class="btn btn-small btn-danger" data-action="delete-orphaned-application" data-id="${escapeHtml(application.id)}" data-name="${escapeHtml(application.name)}">Delete</button>` : ''}</td>
            </tr>`).join('');
    } catch (e) {
        setCount('applications', null);
        tbody.innerHTML = '<tr><td colspan="7" class="empty">Failed to load applications</td></tr>';
    }
}

document.getElementById('applicationSearchForm').addEventListener('submit', (event) => {
    event.preventDefault();
    loadApplications();
});

registerActions({
    'switch-tab': (el) => switchTab(el),
    'applications-previous': () => loadApplications(Math.max(1, applicationsPage - 1)),
    'applications-next': () => loadApplications(applicationsPage + 1),
    'clear-application-search': () => {
        document.getElementById('applicationSearch').value = '';
        loadApplications();
    },
    'approve-teacher': (el) => openRequestReview(el.dataset.id, el.dataset.account, JSON.parse(el.dataset.course)),
    'make-teacher': (el) => openTeacherModal({mode: 'make', userId: el.dataset.id, account: el.dataset.account}),
    'remove-teacher': (el) => removeTeacher(el.dataset.id, el.dataset.account),
    'close-teacher': () => closeTeacherModal(),
    'decline-teacher': (el) => openLegacyRequest(el.dataset.id, el.dataset.account),
    'review-course': (el) => openCourseReview(el.dataset.id),
    'reject-teacher-modal': () => rejectFromModal(),
    'suspend-course': (el) => suspendCourse(el.dataset.id, el.dataset.name),
    'course-invitations': (el) => toggleCourseInvitations(el.dataset.id),
    'delete-course': (el) => deleteCourse(el.dataset.id, el.dataset.name, el.dataset.active === 'true'),
    'courses-previous': () => loadCourses(Math.max(1, coursesPage - 1)),
    'courses-next': () => loadCourses(coursesPage + 1),
    'take-over-application': (el) => takeOverApplication(el.dataset.id, el.dataset.name),
    'delete-orphaned-application': (el) => deleteOrphanedApplication(el.dataset.id, el.dataset.name),
    'delete-revoked': () => deleteRevokedTokens(),
    'revoke-token': (el) => revokeToken(el.dataset.id),
    'delete-token': (el) => deleteToken(el.dataset.id),
    'reset-password': (el) => openPasswordModal(el.dataset.id),
    'delete-user': (el) => deleteUser(el.dataset.id, el.dataset.account),
    'toggle-admin': (el) => toggleAdmin(el.dataset.id, el.dataset.account, el.dataset.admin === 'true'),
    'revoke-credentials': (el) => revokeCredentials(el.dataset.id, el.dataset.account),
    'restore-oauth': () => restoreOAuthAccount(),
    'users-previous': () => loadUsers(Math.max(1, usersPage - 1)),
    'users-next': () => loadUsers(usersPage + 1),
    'clear-user-search': () => {
        document.getElementById('userSearch').value = '';
        loadUsers();
    },
    'edit-role': (el) => editRole(JSON.parse(el.dataset.role)),
    'delete-role': (el) => deleteRole(el.dataset.id, el.dataset.name, el.dataset.users),
    'cancel-role-edit': () => cancelRoleEdit(),
    'edit-user-roles': (el) => openUserRoles(el.dataset.id, el.dataset.account, JSON.parse(el.dataset.roles)),
    'submit-user-roles': () => submitUserRoles(),
    'close-user-roles': () => closeUserRoles(),
    'toggle-password': () => togglePasswordVisibility(),
    'submit-password': () => submitPasswordReset(),
    'close-password': () => closePasswordModal(),
});

document.getElementById('newPasswordInput').addEventListener('keydown', (event) => {
    if (event.key === 'Enter') submitPasswordReset();
});

document.getElementById('userSearchForm').addEventListener('submit', (event) => {
    event.preventDefault();
    loadUsers();
});

const COURSES_ENABLED = document.querySelector('meta[name="courses-enabled"]')?.content === 'true';

let usersPage = 1;

function toLocalDateTime(utcStr) {
    if (!utcStr) return '';
    const date = new Date(utcStr);
    return date.toLocaleString();
}

function toLocalDate(utcStr) {
    if (!utcStr) return '';
    const date = new Date(utcStr);
    return date.toLocaleDateString();
}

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
    if (tabName === 'applications') {
        loadApplications();
    }
}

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
        document.getElementById('usersPage').textContent = `Page ${page}`;
        
        if (users.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" class="empty">${search ? 'No users match' : 'No users'}</td></tr>`;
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
                        ? `<span class="badge badge-pending" title="Requested ${escapeHtml(new Date(user.teacher_requested_at).toLocaleString())}">Teacher requested</span>${describeRequestedCourse(user.teacher_request_course)}`
                        : ''}
                    ${user.teacher_until ? `<div class="muted">Teacher until ${escapeHtml(new Date(user.teacher_until).toLocaleDateString())}</div>` : ''}
                    ${user.roles.length === 0 && !user.teacher_requested_at ? '<span style="color:#999;">none</span>' : ''}
                </td>
                <td>${new Date(user.created_at).toLocaleString()}</td>
                <td>
                    ${user.has_password
                        ? `<button class="btn btn-small" data-action="reset-password" data-id="${escapeHtml(user.id)}">Reset Password</button>`
                        : ''}
                    ${user.is_course_user ? '' : `<button class="btn btn-small" data-action="edit-user-roles" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-roles="${escapeHtml(JSON.stringify(user.roles))}">Edit Roles</button>
                    <button class="btn btn-small" data-action="toggle-admin" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-admin="${user.is_admin}">${user.is_admin ? 'Remove Admin' : 'Make Admin'}</button>
                    ${user.is_teacher
                        ? `<button class="btn btn-small" data-action="remove-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Remove Teacher</button>`
                        : user.teacher_requested_at || !COURSES_ENABLED ? '' : `<button class="btn btn-small" data-action="make-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Make Teacher</button>`}
                    ${user.teacher_requested_at && user.teacher_request_course ? `<button class="btn btn-small" data-action="approve-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}" data-course="${escapeHtml(JSON.stringify(user.teacher_request_course))}">Approve</button>` : ''}
                    ${user.teacher_requested_at ? `
                    <button class="btn btn-small" data-action="decline-teacher" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Deny</button>` : ''}`}
                    <button class="btn btn-small btn-danger" data-action="revoke-credentials" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Revoke All Credentials</button>
                    <button class="btn btn-small btn-danger" data-action="delete-user" data-id="${escapeHtml(user.id)}" data-account="${escapeHtml(describeAccount(user))}">Delete</button>
                </td>
            </tr>
        `).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="6" class="empty">Failed to load users</td></tr>';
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

// The teacher dialog: Make Teacher describes a new course; approving a
// request shows the requested course and lets the quota be changed.
let _teacherModal = null;

function setTeacherField(id, value, editable) {
    const input = document.getElementById(id);
    input.value = value ?? '';
    input.disabled = !editable;
}

function openTeacherModal(userId, account, course) {
    _teacherModal = {userId, approving: Boolean(course)};
    document.getElementById('teacherModalTitle').textContent = course ? 'Approve teacher request' : 'Make Teacher';
    document.getElementById('teacherModalSubmit').textContent = course ? 'Approve' : 'Make Teacher';
    document.getElementById('teacherModalAccount').textContent = account;
    const lastDay = course
        ? new Date(new Date(course.ends_at).getTime() - 86400000).toISOString().slice(0, 10) : '';
    setTeacherField('teacherCourseName', course?.name, !course);
    setTeacherField('teacherCourseStarts', course?.starts_at.slice(0, 10), !course);
    setTeacherField('teacherCourseEnds', lastDay, !course);
    setTeacherField('teacherCourseSeats', course?.max_seats, !course);
    setTeacherField('teacherStudentLimit', course?.requested_student_limit, true);
    setTeacherField('teacherCourseLimit', course?.requested_course_limit, true);
    setTeacherField('teacherRateK', '', true);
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

document.getElementById('teacherForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!_teacherModal) return;
    const {userId, approving} = _teacherModal;
    const body = {
        student_limit: numberOrNull('teacherStudentLimit'),
        course_limit: numberOrNull('teacherCourseLimit'),
    };
    const rateK = numberOrNull('teacherRateK');
    if (rateK !== null) body.rate_k = rateK;
    if (!approving) {
        Object.assign(body, {
            name: document.getElementById('teacherCourseName').value,
            starts_on: document.getElementById('teacherCourseStarts').value,
            ends_on: document.getElementById('teacherCourseEnds').value,
            max_seats: Number(document.getElementById('teacherCourseSeats').value),
        });
    }
    const url = approving
        ? `/api/admin/users/${encodeURIComponent(userId)}/teacher-request/approve`
        : `/api/admin/users/${encodeURIComponent(userId)}/teacher`;
    const response = await fetch(url, {
        method: 'POST',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify(body),
    });
    if (!response.ok) {
        alert((approving ? 'Approval failed: ' : 'Make Teacher failed: ') + await errorMessage(response));
        return;
    }
    closeTeacherModal();
    loadUsers(usersPage);
});

function describeRequestedCourse(course) {
    if (!course) return '';
    const last = new Date(new Date(course.ends_at).getTime() - 86400000).toISOString().slice(0, 10);
    const limit = value => value == null ? 'no limit' : value.toLocaleString();
    return `<div class="muted">"${escapeHtml(course.name)}", ${escapeHtml(course.starts_at.slice(0, 10))} to ${escapeHtml(last)},
        ${course.max_seats} seats; per student ${escapeHtml(limit(course.requested_student_limit))},
        per course ${escapeHtml(limit(course.requested_course_limit))}</div>`;
}

async function declineTeacher(userId, account) {
    const note = prompt(`Deny the teacher-role request of ${account}? They are told by email; you may add a reason:`, '');
    if (note === null) return;
    const response = await fetch(`/api/admin/users/${encodeURIComponent(userId)}/teacher-request/deny`, {
        method: 'POST',
        headers: csrfHeaders({'Content-Type': 'application/json'}),
        body: JSON.stringify({note: note.trim() || null}),
    });
    if (!response.ok) alert('Deny failed: ' + await errorMessage(response));
    loadUsers(usersPage);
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

async function loadRoles() {
    const tbody = document.getElementById('rolesTableBody');
    try {
        const roles = await fetchRoles();
        tbody.innerHTML = roles.map(role => `
            <tr>
                <td><span class="badge ${role.name === 'admin' ? 'badge-admin' : 'badge-role'}">${escapeHtml(role.name)}</span>${role.builtin ? ' <small>built-in</small>' : ''}</td>
                <td>${escapeHtml(role.description || '')}</td>
                <td>${grantsText(role)}</td>
                <td>${role.user_count}</td>
                <td>${role.builtin ? '' : `
                    <button class="btn btn-small" data-action="edit-role" data-role="${escapeHtml(JSON.stringify(role))}">Edit</button>
                    <button class="btn btn-small btn-danger" data-action="delete-role" data-id="${escapeHtml(role.id)}" data-name="${escapeHtml(role.name)}" data-users="${role.user_count}">Delete</button>`}
                </td>
            </tr>
        `).join('');
    } catch (error) {
        tbody.innerHTML = '<tr><td colspan="5" class="empty">Failed to load roles</td></tr>';
    }
}

function editRole(role) {
    document.getElementById('roleId').value = role.id;
    document.getElementById('roleName').value = role.name;
    document.getElementById('roleDescription').value = role.description || '';
    document.getElementById('roleGrantsAdmin').checked = role.grants_admin;
    document.getElementById('roleGrantsTeaching').checked = role.grants_teaching;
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
        if (courses.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" class="empty">No courses</td></tr>';
            return;
        }
        tbody.innerHTML = courses.map(course => `
            <tr>
                <td>${escapeHtml(course.name)}</td>
                <td>${course.teacher_email ? `${escapeHtml(course.teacher_name)} &lt;${escapeHtml(course.teacher_email)}&gt;` : '<span class="muted">deleted</span>'}</td>
                <td>${toLocalDate(course.starts_at)} – ${toLocalDateTime(course.ends_at)}</td>
                <td>${course.seats_claimed} / ${course.max_seats}</td>
                <td>${adminQuotaText(course)}</td>
                <td>${course.suspended_at ? `Closed: ${escapeHtml(course.suspended_reason || '')}` : (course.active ? 'Active' : 'Ended')}</td>
                <td>${course.active ? `<button class="btn btn-small" data-action="approve-quota" data-id="${escapeHtml(course.id)}" data-name="${escapeHtml(course.name)}" data-student="${(course.quota_status === 'approved' ? course.student_limit : course.requested_student_limit) ?? ''}" data-course="${(course.quota_status === 'approved' ? course.course_limit : course.requested_course_limit) ?? ''}" data-rate="${course.rate_k ?? ''}">${course.quota_status === 'approved' ? 'Change quota' : 'Approve quota'}</button>` : ''}
                    ${course.active && course.quota_status === 'pending' ? `<button class="btn btn-small btn-danger" data-action="reject-quota" data-id="${escapeHtml(course.id)}" data-name="${escapeHtml(course.name)}">Reject quota</button>` : ''}
                    <button class="btn btn-small" data-action="course-invitations" data-id="${escapeHtml(course.id)}">Students</button>
                    ${course.active
                    ? `<button class="btn btn-small btn-danger" data-action="suspend-course" data-id="${escapeHtml(course.id)}" data-name="${escapeHtml(course.name)}">Suspend</button>`
                    : ''}
                    <button class="btn btn-small btn-danger" data-action="delete-course" data-id="${escapeHtml(course.id)}" data-name="${escapeHtml(course.name)}" data-active="${course.active}">Delete</button></td>
            </tr>
            <tr id="course-invitations-${escapeHtml(course.id)}" hidden><td colspan="7"></td></tr>`).join('');
    } catch (e) {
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
        <h4>Students</h4>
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
    cell.innerHTML = students + (invitations.length === 0 ? '' : '<h4>Invitations</h4>') + (invitations.length === 0 ? '' : `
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

function askNumber(question, current, check) {
    const answer = prompt(question, current);
    if (answer === null) return undefined;
    if (answer.trim() === '') return null;
    const value = Number(answer);
    if (!check(value)) {
        alert('That value is not allowed');
        return undefined;
    }
    return value;
}

async function approveQuota(el) {
    const whole = (value) => Number.isInteger(value) && value >= 1;
    const studentLimit = askNumber(`Tokens per student for "${el.dataset.name}" (empty: no limit)`, el.dataset.student, whole);
    if (studentLimit === undefined) return;
    const courseLimit = askNumber('Tokens for the whole course (empty: no limit)', el.dataset.course, whole);
    if (courseLimit === undefined) return;
    const rateK = askNumber('rateK, the rate-limit factor for students, between 0 and 1 (empty: default)', el.dataset.rate,
        (value) => value > 0 && value < 1);
    if (rateK === undefined) return;
    const body = {student_limit: studentLimit, course_limit: courseLimit};
    if (rateK !== null) body.rate_k = rateK;
    const response = await fetch(`/api/admin/courses/${encodeURIComponent(el.dataset.id)}/quota/approve`, {
        method: 'POST', headers: csrfHeaders({'Content-Type': 'application/json'}), body: JSON.stringify(body),
    });
    if (!response.ok) alert(`Quota not approved: ${await errorMessage(response)}`);
    loadCourses(coursesPage);
}

async function rejectQuota(el) {
    const note = prompt(`Why is the quota of "${el.dataset.name}" rejected? The teacher sees this note.`);
    if (!note) return;
    const response = await fetch(`/api/admin/courses/${encodeURIComponent(el.dataset.id)}/quota/reject`, {
        method: 'POST', headers: csrfHeaders({'Content-Type': 'application/json'}), body: JSON.stringify({note}),
    });
    if (!response.ok) alert(`Quota not rejected: ${await errorMessage(response)}`);
    loadCourses(coursesPage);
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
        if (applications.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" class="empty">${search ? 'No applications match' : 'No applications'}</td></tr>`;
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
                <td>${toLocalDate(application.created_at)}</td>
                <td>${application.orphaned_at ? `
                    <button class="btn btn-small" data-action="take-over-application" data-id="${escapeHtml(application.id)}" data-name="${escapeHtml(application.name)}">Take over</button>
                    <button class="btn btn-small btn-danger" data-action="delete-orphaned-application" data-id="${escapeHtml(application.id)}" data-name="${escapeHtml(application.name)}">Delete</button>` : ''}</td>
            </tr>`).join('');
    } catch (e) {
        tbody.innerHTML = '<tr><td colspan="6" class="empty">Failed to load applications</td></tr>';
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
    'approve-teacher': (el) => openTeacherModal(el.dataset.id, el.dataset.account, JSON.parse(el.dataset.course)),
    'make-teacher': (el) => openTeacherModal(el.dataset.id, el.dataset.account, null),
    'remove-teacher': (el) => removeTeacher(el.dataset.id, el.dataset.account),
    'close-teacher': () => closeTeacherModal(),
    'decline-teacher': (el) => declineTeacher(el.dataset.id, el.dataset.account),
    'approve-quota': (el) => approveQuota(el),
    'reject-quota': (el) => rejectQuota(el),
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

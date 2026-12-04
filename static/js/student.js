/* SmartAttend AI - Student Dashboard Controller */

window.StudentApp = (() => {
  const charts = {};

  function switchSection(name) {
    document.querySelectorAll('.stu-section').forEach((s) => s.classList.add('d-none'));
    const target = document.getElementById(`sec-${name}`);
    if (target) target.classList.remove('d-none');

    document.querySelectorAll('#appSidebar .sidebar-link').forEach((b) => {
      b.classList.toggle('active', b.dataset.section === name);
    });

    const titles = {
      overview: 'Attendance Overview',
      history: 'Personal Attendance History',
      profile: 'Profile & Biometric Privacy',
    };
    document.getElementById('stuPageTitle').textContent = titles[name] || 'Student Portal';

    if (name === 'profile') loadProfile();
  }

  async function loadDashboard() {
    try {
      const qs = new URLSearchParams();
      const sub = document.getElementById('stuHistSubject').value;
      const status = document.getElementById('stuHistStatus').value;
      const dfrom = document.getElementById('stuHistFrom').value;
      const dto = document.getElementById('stuHistTo').value;
      if (sub) qs.set('subject_id', sub);
      if (status) qs.set('status', status);
      if (dfrom) qs.set('date_from', dfrom);
      if (dto) qs.set('date_to', dto);

      const data = await SmartAttend.apiFetch(`/api/student/dashboard?${qs.toString()}`);
      const ov = data.overall;

      // Low Attendance Warning (< 75%)
      const warnBox = document.getElementById('lowAttendanceWarning');
      const lowSubs = (data.subject_wise || []).filter((s) => s.total_sessions > 0 && Number(s.percentage) < ov.low_threshold_pct);
      if (ov.low_attendance_warning || lowSubs.length > 0) {
        warnBox.classList.remove('d-none');
        warnBox.classList.add('d-flex');
        const subNames = lowSubs.map((s) => `${s.subject_code} (${s.percentage}%)`).join(', ');
        document.getElementById('lowAttendanceText').textContent =
          ov.low_attendance_warning
            ? `Your overall attendance is ${ov.percentage}% (below the required ${ov.low_threshold_pct}%). ${subNames ? 'Low subjects: ' + subNames : ''}`
            : `Attention required in: ${subNames} (below ${ov.low_threshold_pct}%).`;
      } else {
        warnBox.classList.add('d-none');
        warnBox.classList.remove('d-flex');
      }

      // KPI Cards
      const kpis = [
        { label: 'Overall Attendance', val: `${ov.percentage}%`, icon: 'bi-pie-chart-fill', sub: `Minimum required: ${ov.low_threshold_pct}%` },
        { label: 'Sessions Attended', val: ov.attended, icon: 'bi-check2-circle', sub: 'Present + Late' },
        { label: 'Sessions Missed', val: ov.absent, icon: 'bi-x-circle', sub: 'Marked Absent' },
        { label: 'Total Conducted', val: ov.total_sessions, icon: 'bi-calendar-event', sub: `${(data.subject_wise || []).length} Enrolled Subjects` },
      ];
      document.getElementById('stuKpiGrid').innerHTML = kpis
        .map(
          (k) => `
          <div class="col-6 col-lg-3">
            <div class="kpi-card d-flex justify-content-between align-items-start">
              <div>
                <div class="text-muted small fw-semibold mb-1">${k.label}</div>
                <div class="fs-3 fw-bold lh-1 mb-1">${k.val}</div>
                <div class="small text-muted">${k.sub}</div>
              </div>
              <div class="kpi-icon bg-navy-soft"><i class="bi ${k.icon}"></i></div>
            </div>
          </div>`
        )
        .join('');

      // Subject-wise table & dropdown
      const subSel = document.getElementById('stuHistSubject');
      const curSubVal = subSel.value;
      subSel.innerHTML =
        '<option value="">All Subjects</option>' +
        (data.subject_wise || [])
          .map((s) => `<option value="${s.subject_id}">${SmartAttend.escapeHtml(s.subject_code)} - ${SmartAttend.escapeHtml(s.subject_name)}</option>`)
          .join('');
      subSel.value = curSubVal;

      document.getElementById('stuSubjectTableBody').innerHTML = (data.subject_wise || []).length
        ? data.subject_wise
            .map((s) => {
              const isLow = s.total_sessions > 0 && Number(s.percentage) < ov.low_threshold_pct;
              return `
                <tr>
                  <td class="fw-semibold">${SmartAttend.escapeHtml(s.subject_code)}</td>
                  <td>${SmartAttend.escapeHtml(s.subject_name)}</td>
                  <td class="small">${SmartAttend.escapeHtml(s.faculty_name || '-')}</td>
                  <td>${s.attended} / ${s.total_sessions}</td>
                  <td><span class="badge ${isLow ? 'text-bg-danger' : 'text-bg-success'}">${s.percentage}%</span></td>
                </tr>`;
            })
            .join('')
        : '<tr><td colspan="5" class="text-center text-muted py-3">No enrolled subjects.</td></tr>';

      // Daily summary
      document.getElementById('stuDailyBody').innerHTML = (data.daily || []).length
        ? data.daily
            .map(
              (d) => `
              <tr>
                <td>${d.date_label}</td>
                <td><span class="badge text-bg-success">${d.present_count}</span></td>
                <td><span class="badge text-bg-danger">${d.absent_count}</span></td>
                <td>${d.total_count}</td>
              </tr>`
            )
            .join('')
        : '<tr><td colspan="4" class="text-center text-muted py-3">No daily attendance yet.</td></tr>';

      // History table
      document.getElementById('stuHistoryBody').innerHTML = (data.history || []).length
        ? data.history
            .map(
              (h) => `
              <tr>
                <td>${h.attendance_date}</td>
                <td>${h.attendance_time}</td>
                <td>${SmartAttend.escapeHtml(h.subject_code)} - ${SmartAttend.escapeHtml(h.subject_name)}</td>
                <td>${SmartAttend.escapeHtml(h.faculty_name)}</td>
                <td>${SmartAttend.statusBadge(h.status)}</td>
                <td class="small">${h.marking_method === 'FACE_RECOGNITION' ? 'Face ML' : 'Manual'}</td>
              </tr>`
            )
            .join('')
        : '<tr><td colspan="6" class="text-center text-muted py-3">No attendance history recorded yet.</td></tr>';

      // Charts
      if (charts.subject) charts.subject.destroy();
      charts.subject = new Chart(document.getElementById('stuChartSubject'), {
        type: 'bar',
        data: {
          labels: (data.subject_wise || []).map((s) => s.subject_code),
          datasets: [{ label: 'Attendance %', data: (data.subject_wise || []).map((s) => s.percentage), backgroundColor: '#1d4ed8' }],
        },
        options: { scales: { y: { min: 0, max: 100 } } },
      });

      const monthlyRev = [...(data.monthly || [])].reverse();
      if (charts.monthly) charts.monthly.destroy();
      charts.monthly = new Chart(document.getElementById('stuChartMonthly'), {
        type: 'line',
        data: {
          labels: monthlyRev.map((m) => m.month_label),
          datasets: [{ label: 'Monthly %', data: monthlyRev.map((m) => m.percentage), borderColor: '#0f294a', tension: 0.3, fill: true, backgroundColor: 'rgba(29,78,216,0.1)' }],
        },
        options: { scales: { y: { min: 0, max: 100 } } },
      });
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  async function loadProfile() {
    try {
      const res = await SmartAttend.apiFetch('/api/student/profile');
      const p = res.profile;
      document.getElementById('stuProfileCard').innerHTML = `
        <div class="d-flex align-items-center gap-3 mb-3">
          ${SmartAttend.renderAvatar(p.profile_photo_path, p.full_name, 'avatar-lg')}
          <div>
            <h5 class="fw-bold mb-1">${SmartAttend.escapeHtml(p.full_name)}</h5>
            <div class="text-muted small">USN: <strong>${SmartAttend.escapeHtml(p.usn)}</strong></div>
            <div class="text-muted small">${SmartAttend.escapeHtml(p.department_name)} (${SmartAttend.escapeHtml(p.department_code)})</div>
          </div>
        </div>
        <hr />
        <div class="row g-2 small">
          <div class="col-6"><strong>Email:</strong><br/>${SmartAttend.escapeHtml(p.email)}</div>
          <div class="col-6"><strong>Phone:</strong><br/>${SmartAttend.escapeHtml(p.phone)}</div>
          <div class="col-6"><strong>Semester / Section:</strong><br/>Sem ${p.semester} - ${SmartAttend.escapeHtml(p.section)}</div>
          <div class="col-6"><strong>Academic Year:</strong><br/>${SmartAttend.escapeHtml(p.academic_year)}</div>
        </div>
      `;

      document.getElementById('stuBiometricStatus').innerHTML = p.face_enrolled
        ? `<div class="alert alert-success py-2 small mb-0">
             <strong>Enrolled (${p.embedding_count} encrypted templates)</strong><br/>
             Consent recorded at: ${p.biometric_consent_at || 'N/A'}
           </div>`
        : `<div class="alert alert-secondary py-2 small mb-0">
             No facial biometric templates currently stored for your account.
           </div>`;
      document.getElementById('revokeBiometricBtn').disabled = !p.face_enrolled;
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  async function init() {
    document.querySelectorAll('#appSidebar .sidebar-link').forEach((btn) => {
      btn.addEventListener('click', () => switchSection(btn.dataset.section));
    });

    document.getElementById('revokeBiometricBtn').addEventListener('click', async () => {
      if (!confirm('Revoke biometric consent and permanently delete all your facial embeddings?')) return;
      try {
        const res = await SmartAttend.apiFetch('/api/student/biometrics/revoke', { method: 'POST' });
        SmartAttend.showToast(res.message, 'success');
        loadProfile();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    await loadDashboard();
  }

  return { init, loadDashboard };
})();

document.addEventListener('DOMContentLoaded', () => StudentApp.init());

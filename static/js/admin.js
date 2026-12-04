/* SmartAttend AI - Admin Dashboard Controller */

window.AdminApp = (() => {
  const state = {
    departments: [],
    classes: [],
    faculty: [],
    subjects: [],
    students: [],
    charts: {},
    enrollStream: null,
    capturedFrames: [],
  };

  function switchSection(name) {
    document.querySelectorAll('.admin-section').forEach((s) => s.classList.add('d-none'));
    const target = document.getElementById(`sec-${name}`);
    if (target) target.classList.remove('d-none');

    document.querySelectorAll('#appSidebar .sidebar-link').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.section === name);
    });

    const titles = {
      overview: 'Executive Overview',
      analytics: 'Attendance Analytics',
      students: 'Student Management',
      enrollment: 'Face Enrollment Module',
      faculty: 'Faculty Management',
      academics: 'Departments, Classes & Subjects',
      attendance: 'Attendance Records & Reports',
      users: 'User Account Management',
      audit: 'Audit Logs & System Settings',
    };
    document.getElementById('pageTitle').textContent = titles[name] || 'Admin Console';

    if (name === 'overview') loadOverview();
    if (name === 'analytics') loadAnalytics();
    if (name === 'students') loadStudents();
    if (name === 'enrollment') {
      loadEnrollmentStudents();
      SmartAttend.apiFetch('/api/face/warmup', { method: 'POST' }).catch(() => {});
    }
    if (name === 'faculty') loadFaculty();
    if (name === 'academics') loadAcademics();
    if (name === 'attendance') loadAttendance();
    if (name === 'users') loadUsers();
    if (name === 'audit') loadAuditAndSettings();
  }

  async function loadReferenceLists() {
    const [dRes, cRes, fRes, sRes] = await Promise.all([
      SmartAttend.apiFetch('/api/admin/departments'),
      SmartAttend.apiFetch('/api/admin/classes'),
      SmartAttend.apiFetch('/api/admin/faculty'),
      SmartAttend.apiFetch('/api/admin/subjects'),
    ]);
    state.departments = dRes.departments || [];
    state.classes = cRes.classes || [];
    state.faculty = fRes.faculty || [];
    state.subjects = sRes.subjects || [];
    populateReferenceDropdowns();
  }

  function populateReferenceDropdowns() {
    const deptOpts = state.departments
      .map((d) => `<option value="${d.id}">${SmartAttend.escapeHtml(d.code)} - ${SmartAttend.escapeHtml(d.name)}</option>`)
      .join('');

    ['studentDeptFilter', 'analyticsDeptFilter', 'attDeptFilter'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = `<option value="">All Departments</option>${deptOpts}`;
    });
    ['stuDeptId', 'facDeptId', 'clsDeptId', 'assignDeptId'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = deptOpts;
    });

    const subOpts = state.subjects
      .map((s) => `<option value="${s.id}">${SmartAttend.escapeHtml(s.code)} - ${SmartAttend.escapeHtml(s.name)}</option>`)
      .join('');
    ['analyticsSubjectFilter', 'attSubjectFilter'].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.innerHTML = `<option value="">All Subjects</option>${subOpts}`;
    });

    const clsEl = document.getElementById('subClassId');
    if (clsEl) {
      clsEl.innerHTML = state.classes
        .map((c) => `<option value="${c.id}">${SmartAttend.escapeHtml(c.department_code)} Sem ${c.semester} Sec ${SmartAttend.escapeHtml(c.section)} (${SmartAttend.escapeHtml(c.academic_year)})</option>`)
        .join('');
    }
    const facEl = document.getElementById('subFacultyId');
    if (facEl) {
      facEl.innerHTML =
        '<option value="">Unassigned</option>' +
        state.faculty
          .map((f) => `<option value="${f.id}">${SmartAttend.escapeHtml(f.full_name)} (${SmartAttend.escapeHtml(f.employee_code)})</option>`)
          .join('');
    }
  }

  async function loadOverview() {
    try {
      const data = await SmartAttend.apiFetch('/api/admin/overview');
      const k = data.kpis;
      const cards = [
        { label: 'Total Students', val: k.total_students, icon: 'bi-people-fill', sub: `${k.enrolled_faces} face-enrolled` },
        { label: 'Total Faculty', val: k.total_faculty, icon: 'bi-person-badge-fill', sub: 'Active educators' },
        { label: 'Total Subjects', val: k.total_subjects, icon: 'bi-journal-bookmark-fill', sub: 'Across departments' },
        { label: 'Total Sessions', val: k.total_sessions, icon: 'bi-calendar2-check-fill', sub: `${k.active_sessions} active now` },
        { label: "Today's Present", val: k.today_present, icon: 'bi-check-circle-fill', sub: 'Verified today' },
        { label: "Today's Absent", val: k.today_absent, icon: 'bi-x-circle-fill', sub: 'Marked absent today' },
        { label: 'Overall Attendance', val: `${k.overall_attendance_pct}%`, icon: 'bi-graph-up-arrow', sub: 'Cumulative rate' },
      ];
      document.getElementById('adminKpiGrid').innerHTML = cards
        .map(
          (c) => `
          <div class="col-6 col-md-4 col-xl-3">
            <div class="kpi-card d-flex justify-content-between align-items-start">
              <div>
                <div class="text-muted small fw-semibold mb-1">${c.label}</div>
                <div class="fs-3 fw-bold lh-1 mb-1">${c.val}</div>
                <div class="small text-muted">${c.sub}</div>
              </div>
              <div class="kpi-icon bg-navy-soft"><i class="bi ${c.icon}"></i></div>
            </div>
          </div>`
        )
        .join('');

      const tbody = document.getElementById('recentSessionsBody');
      const rows = data.recent_sessions || [];
      tbody.innerHTML = rows.length
        ? rows
            .map(
              (r) => `
              <tr>
                <td class="fw-semibold">${SmartAttend.escapeHtml(r.session_code)}</td>
                <td>${SmartAttend.escapeHtml(r.subject_code)} - ${SmartAttend.escapeHtml(r.subject_name)}</td>
                <td>${SmartAttend.escapeHtml(r.faculty_name)}</td>
                <td>${SmartAttend.escapeHtml(r.department_code)} S${r.semester}${SmartAttend.escapeHtml(r.section)}</td>
                <td>${r.session_date} ${r.start_time}</td>
                <td><span class="badge text-bg-success">${r.present_count || 0}</span></td>
                <td><span class="badge text-bg-danger">${r.absent_count || 0}</span></td>
                <td>${SmartAttend.statusBadge(r.status)}</td>
              </tr>`
            )
            .join('')
        : '<tr><td colspan="8" class="text-center text-muted py-4">No attendance sessions recorded yet.</td></tr>';
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  function renderChart(key, canvasId, config) {
    if (state.charts[key]) state.charts[key].destroy();
    const ctx = document.getElementById(canvasId);
    if (ctx) state.charts[key] = new Chart(ctx, config);
  }

  async function loadAnalytics() {
    try {
      const dept = document.getElementById('analyticsDeptFilter').value;
      const sub = document.getElementById('analyticsSubjectFilter').value;
      const qs = new URLSearchParams();
      if (dept) qs.set('department_id', dept);
      if (sub) qs.set('subject_id', sub);
      const data = await SmartAttend.apiFetch(`/api/analytics/overview?${qs.toString()}`);

      renderChart('daily', 'chartDaily', {
        type: 'bar',
        data: {
          labels: data.daily.map((d) => d.label),
          datasets: [
            { label: 'Present', data: data.daily.map((d) => d.present_count), backgroundColor: '#1d4ed8' },
            { label: 'Absent', data: data.daily.map((d) => d.absent_count), backgroundColor: '#ef4444' },
          ],
        },
        options: { responsive: true, scales: { y: { beginAtZero: true } } },
      });

      const pva = data.present_vs_absent;
      renderChart('pva', 'chartPresentAbsent', {
        type: 'doughnut',
        data: {
          labels: ['Present', 'Late', 'Absent'],
          datasets: [{ data: [pva.present, pva.late, pva.absent], backgroundColor: ['#10b981', '#f59e0b', '#ef4444'] }],
        },
        options: { responsive: true },
      });

      renderChart('weekly', 'chartWeekly', {
        type: 'line',
        data: {
          labels: data.weekly.map((w) => w.label),
          datasets: [{ label: 'Weekly Attendance %', data: data.weekly.map((w) => w.pct), borderColor: '#0f294a', tension: 0.3, fill: true, backgroundColor: 'rgba(29,78,216,0.1)' }],
        },
        options: { responsive: true, scales: { y: { min: 0, max: 100 } } },
      });

      renderChart('monthly', 'chartMonthly', {
        type: 'bar',
        data: {
          labels: data.monthly.map((m) => m.label),
          datasets: [{ label: 'Monthly Attendance %', data: data.monthly.map((m) => m.pct), backgroundColor: '#2563eb' }],
        },
        options: { responsive: true, scales: { y: { min: 0, max: 100 } } },
      });

      renderChart('subject', 'chartSubject', {
        type: 'bar',
        data: {
          labels: data.subject_wise.map((s) => s.subject_code),
          datasets: [{ label: 'Attendance %', data: data.subject_wise.map((s) => s.pct), backgroundColor: '#0f294a' }],
        },
        options: { responsive: true, scales: { y: { min: 0, max: 100 } } },
      });

      renderChart('dept', 'chartDepartment', {
        type: 'bar',
        data: {
          labels: data.department_wise.map((d) => d.department_code),
          datasets: [{ label: 'Attendance %', data: data.department_wise.map((d) => d.pct), backgroundColor: '#3b82f6' }],
        },
        options: { responsive: true, scales: { y: { min: 0, max: 100 } } },
      });

      renderChart('trends', 'chartTrends', {
        type: 'line',
        data: {
          labels: data.trends.map((t) => `${t.subject_code} (${t.session_date})`),
          datasets: [{ label: 'Session Attendance %', data: data.trends.map((t) => t.pct), borderColor: '#1d4ed8', tension: 0.25 }],
        },
        options: { responsive: true, scales: { y: { min: 0, max: 100 } } },
      });

      const belowBody = document.getElementById('below75Body');
      belowBody.innerHTML = data.below_75.length
        ? data.below_75
            .map(
              (b) => `
              <tr>
                <td class="fw-semibold">${SmartAttend.escapeHtml(b.usn)}</td>
                <td>${SmartAttend.escapeHtml(b.student_name)}</td>
                <td>${SmartAttend.escapeHtml(b.department_code)}</td>
                <td>S${b.semester} ${SmartAttend.escapeHtml(b.section)}</td>
                <td>${b.attended_sessions} / ${b.total_sessions}</td>
                <td><span class="badge text-bg-danger">${b.attendance_pct}%</span></td>
              </tr>`
            )
            .join('')
        : '<tr><td colspan="6" class="text-center text-muted py-3">No students currently below threshold.</td></tr>';
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  // ---------------- STUDENTS ----------------
  async function loadStudents() {
    const qs = new URLSearchParams();
    const search = document.getElementById('studentSearchInput').value.trim();
    const dept = document.getElementById('studentDeptFilter').value;
    const sem = document.getElementById('studentSemFilter').value;
    if (search) qs.set('search', search);
    if (dept) qs.set('department_id', dept);
    if (sem) qs.set('semester', sem);

    const res = await SmartAttend.apiFetch(`/api/admin/students?${qs.toString()}`);
    state.students = res.students || [];
    const tbody = document.getElementById('studentsTableBody');
    tbody.innerHTML = state.students.length
      ? state.students
          .map(
            (s) => `
            <tr>
              <td>
                <div class="d-flex align-items-center gap-2">
                  ${SmartAttend.renderAvatar(s.profile_photo_path, s.full_name)}
                  <div>
                    <div class="fw-semibold">${SmartAttend.escapeHtml(s.full_name)}</div>
                    <small class="text-muted">${SmartAttend.escapeHtml(s.email)}</small>
                  </div>
                </div>
              </td>
              <td class="fw-semibold">${SmartAttend.escapeHtml(s.usn)}</td>
              <td>${SmartAttend.escapeHtml(s.department_code)}</td>
              <td>Sem ${s.semester} - ${SmartAttend.escapeHtml(s.section)}</td>
              <td class="small">${SmartAttend.escapeHtml(s.phone)}</td>
              <td>
                ${
                  s.face_enrolled
                    ? `<span class="badge text-bg-success"><i class="bi bi-check2-circle me-1"></i>Enrolled (${s.embedding_count})</span>`
                    : `<span class="badge text-bg-secondary">Not Enrolled</span>`
                }
              </td>
              <td class="text-end text-nowrap">
                <button class="btn btn-sm btn-outline-info" onclick="AdminApp.viewStudent(${s.id})" title="View Profile"><i class="bi bi-eye"></i></button>
                <button class="btn btn-sm btn-outline-primary" onclick="AdminApp.openStudentModal(${s.id})" title="Edit"><i class="bi bi-pencil"></i></button>
                <button class="btn btn-sm btn-outline-danger" onclick="AdminApp.deleteStudent(${s.id}, '${SmartAttend.escapeHtml(s.usn)}')" title="Delete"><i class="bi bi-trash"></i></button>
              </td>
            </tr>`
          )
          .join('')
      : '<tr><td colspan="7" class="text-center text-muted py-4">No matching students found.</td></tr>';
  }

  function resetStudentFilters() {
    document.getElementById('studentSearchInput').value = '';
    document.getElementById('studentDeptFilter').value = '';
    document.getElementById('studentSemFilter').value = '';
    loadStudents();
  }

  function openStudentModal(studentId = null) {
    document.getElementById('studentForm').reset();
    document.getElementById('stuEditId').value = studentId || '';
    document.getElementById('studentModalTitle').textContent = studentId ? 'Edit Student' : 'Register New Student';
    document.getElementById('stuPasswordWrap').classList.toggle('d-none', Boolean(studentId));

    if (studentId) {
      const s = state.students.find((x) => x.id === studentId);
      if (s) {
        document.getElementById('stuFullName').value = s.full_name;
        document.getElementById('stuUsn').value = s.usn;
        document.getElementById('stuEmail').value = s.email;
        document.getElementById('stuPhone').value = s.phone;
        document.getElementById('stuDeptId').value = s.department_id;
        document.getElementById('stuSemester').value = s.semester;
        document.getElementById('stuSection').value = s.section;
        document.getElementById('stuAcademicYear').value = s.academic_year || '2026-27';
      }
    }
    new bootstrap.Modal(document.getElementById('studentModal')).show();
  }

  async function viewStudent(studentId) {
    const res = await SmartAttend.apiFetch(`/api/admin/students/${studentId}`);
    const s = res.student;
    const subjectsHtml = (res.subjects || [])
      .map((sub) => {
        const pct = sub.total_sessions > 0 ? ((sub.attended / sub.total_sessions) * 100).toFixed(1) : '0.0';
        return `<tr><td>${SmartAttend.escapeHtml(sub.code)}</td><td>${SmartAttend.escapeHtml(sub.name)}</td><td>${sub.attended}/${sub.total_sessions} (${pct}%)</td></tr>`;
      })
      .join('');

    document.getElementById('studentProfileBody').innerHTML = `
      <div class="d-flex align-items-center gap-3 mb-4">
        ${SmartAttend.renderAvatar(s.profile_photo_path, s.full_name, 'avatar-lg')}
        <div>
          <h5 class="fw-bold mb-1">${SmartAttend.escapeHtml(s.full_name)}</h5>
          <div class="text-muted small">USN: <strong>${SmartAttend.escapeHtml(s.usn)}</strong> &bull; ${SmartAttend.escapeHtml(s.department_name)}</div>
          <div class="text-muted small">Semester ${s.semester}, Section ${SmartAttend.escapeHtml(s.section)} &bull; ${SmartAttend.escapeHtml(s.phone)}</div>
          <div class="mt-2">
            ${s.face_enrolled ? `<span class="badge text-bg-success">Face Enrolled (${s.embedding_count} templates)</span>` : '<span class="badge text-bg-warning">Face Not Enrolled</span>'}
            ${s.biometric_consent ? '<span class="badge bg-info-subtle text-info-emphasis ms-1">Consent Recorded</span>' : ''}
          </div>
        </div>
      </div>
      <h6 class="fw-bold">Enrolled Subjects</h6>
      <table class="table table-sm mb-0">
        <thead><tr><th>Code</th><th>Subject</th><th>Attendance</th></tr></thead>
        <tbody>${subjectsHtml || '<tr><td colspan="3" class="text-muted">No subjects enrolled.</td></tr>'}</tbody>
      </table>
    `;
    new bootstrap.Modal(document.getElementById('studentProfileModal')).show();
  }

  async function deleteStudent(studentId, usn) {
    if (!confirm(`Delete student ${usn} and all associated biometric/attendance records?`)) return;
    await SmartAttend.apiFetch(`/api/admin/students/${studentId}`, { method: 'DELETE' });
    SmartAttend.showToast(`Student ${usn} deleted.`, 'success');
    await loadStudents();
    await loadOverview();
  }

  // ---------------- FACE ENROLLMENT ----------------
  async function loadEnrollmentStudents() {
    const res = await SmartAttend.apiFetch('/api/admin/students');
    state.students = res.students || [];
    const sel = document.getElementById('enrollStudentSelect');
    sel.innerHTML =
      '<option value="">Choose student...</option>' +
      state.students
        .map(
          (s) =>
            `<option value="${s.id}">${SmartAttend.escapeHtml(s.usn)} - ${SmartAttend.escapeHtml(s.full_name)} ${s.face_enrolled ? '(Enrolled)' : ''}</option>`
        )
        .join('');
  }

  function updateEnrollSamplesUI() {
    document.getElementById('enrollSampleBadge').textContent = `${state.capturedFrames.length} / 5 Samples`;
    document.getElementById('submitEnrollBtn').disabled = state.capturedFrames.length < 3;
    const list = document.getElementById('enrollSamplesList');
    if (!state.capturedFrames.length) {
      list.innerHTML = '<li class="list-group-item text-muted">No samples captured yet.</li>';
      return;
    }
    list.innerHTML = state.capturedFrames
      .map(
        (f, i) => `
        <li class="list-group-item d-flex justify-content-between align-items-center">
          <span>Sample #${i + 1} (Quality: ${f.qualityScore.toFixed(2)}, Liveness: ${f.livenessScore.toFixed(2)})</span>
          <span class="badge text-bg-success">LIVE &amp; OK</span>
        </li>`
      )
      .join('');
  }

  function setupEnrollmentControls() {
    const video = document.getElementById('enrollVideo');
    const placeholder = document.getElementById('enrollCameraPlaceholder');
    const startBtn = document.getElementById('startEnrollCamBtn');
    const stopBtn = document.getElementById('stopEnrollCamBtn');
    const capBtn = document.getElementById('captureSampleBtn');
    const autoBtn = document.getElementById('autoCaptureBtn');
    const submitBtn = document.getElementById('submitEnrollBtn');
    const feedback = document.getElementById('enrollQualityFeedback');

    startBtn.addEventListener('click', async () => {
      try {
        state.enrollStream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
        video.srcObject = state.enrollStream;
        placeholder.classList.add('d-none');
        startBtn.disabled = true;
        stopBtn.disabled = false;
        capBtn.disabled = false;
        autoBtn.disabled = false;
        feedback.innerHTML = '<span class="text-success">Webcam active. Position one face cleanly inside frame.</span>';
      } catch (err) {
        SmartAttend.showToast(`Camera error: ${err.message}`, 'danger');
      }
    });

    const stopCam = () => {
      if (state.enrollStream) {
        state.enrollStream.getTracks().forEach((t) => t.stop());
        state.enrollStream = null;
      }
      video.srcObject = null;
      placeholder.classList.remove('d-none');
      startBtn.disabled = false;
      stopBtn.disabled = true;
      capBtn.disabled = true;
      autoBtn.disabled = true;
    };
    stopBtn.addEventListener('click', stopCam);

    function drawEnrollOverlay(res) {
      const canvas = document.getElementById('enrollOverlay');
      if (!canvas) return;
      canvas.width = res.frame_width || video.videoWidth || 640;
      canvas.height = res.frame_height || video.videoHeight || 480;
      const ctx = canvas.getContext('2d');
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (res.bbox) {
        const color = res.valid ? '#10b981' : '#ef4444';
        const label = res.valid
          ? `Quality ${(res.quality?.quality_score ?? 0).toFixed(2)} | Live ${(res.liveness?.liveness_score ?? 0).toFixed(2)}`
          : 'Adjust face';
        SmartAttend.drawHudFace(ctx, canvas.width, canvas.height, res.bbox, label, color, res.kps);
      }
    }

    async function validateAndStoreSample(b64, studentId) {
      try {
        const res = await SmartAttend.apiFetch('/api/face/validate-sample', {
          method: 'POST',
          body: JSON.stringify({ image: b64, student_id: studentId }),
        });
        drawEnrollOverlay(res);
        if (!res.valid) {
          feedback.innerHTML = `<span class="text-danger fw-semibold">${SmartAttend.escapeHtml(res.error)}</span>`;
          return false;
        }
        state.capturedFrames.push({
          image: b64,
          qualityScore: res.quality.quality_score,
          livenessScore: res.liveness.liveness_score,
        });
        updateEnrollSamplesUI();
        feedback.innerHTML = `<span class="text-success fw-semibold">Sample #${state.capturedFrames.length} accepted (Blur ${res.quality.blur_variance}, Size ${res.quality.face_size}px, Liveness ${res.liveness.liveness_score.toFixed(2)}).</span>`;
        return true;
      } catch (err) {
        feedback.innerHTML = `<span class="text-danger">${SmartAttend.escapeHtml(err.message)}</span>`;
        return false;
      }
    }

    async function captureOneSample() {
      const studentId = document.getElementById('enrollStudentSelect').value;
      if (!studentId) {
        SmartAttend.showToast('Please select a student first.', 'warning');
        return false;
      }
      const b64 = SmartAttend.captureVideoFrame(video, 0.9, 800);
      if (!b64) return false;
      return validateAndStoreSample(b64, studentId);
    }

    capBtn.addEventListener('click', captureOneSample);

    const fileUpload = document.getElementById('enrollFileUpload');
    if (fileUpload) {
      fileUpload.addEventListener('change', async (e) => {
        const studentId = document.getElementById('enrollStudentSelect').value;
        if (!studentId) {
          SmartAttend.showToast('Please select a student first.', 'warning');
          fileUpload.value = '';
          return;
        }
        const files = Array.from(e.target.files || []).slice(0, 6);
        for (const file of files) {
          const dataUrl = await new Promise((resolve) => {
            const reader = new FileReader();
            reader.onload = () => resolve(reader.result);
            reader.readAsDataURL(file);
          });
          await validateAndStoreSample(dataUrl, studentId);
        }
        fileUpload.value = '';
      });
    }

    autoBtn.addEventListener('click', async () => {
      state.capturedFrames = [];
      updateEnrollSamplesUI();
      autoBtn.disabled = true;
      let attempts = 0;
      while (state.capturedFrames.length < 5 && attempts < 12 && state.enrollStream) {
        attempts += 1;
        await captureOneSample();
        await new Promise((r) => setTimeout(r, 450));
      }
      autoBtn.disabled = false;
    });

    submitBtn.addEventListener('click', async () => {
      const studentId = document.getElementById('enrollStudentSelect').value;
      const consent = document.getElementById('enrollConsentCheck').checked;
      const replaceExisting = document.getElementById('enrollReplaceCheck').checked;
      if (!studentId) return SmartAttend.showToast('Select a student.', 'warning');
      if (!consent) return SmartAttend.showToast('Biometric consent checkbox must be confirmed.', 'warning');

      submitBtn.disabled = true;
      try {
        const res = await SmartAttend.apiFetch('/api/face/enroll', {
          method: 'POST',
          body: JSON.stringify({
            student_id: Number(studentId),
            frames: state.capturedFrames.map((f) => f.image),
            consent,
            replace_existing: replaceExisting,
          }),
        });
        SmartAttend.showToast(res.message, 'success');
        state.capturedFrames = [];
        updateEnrollSamplesUI();
        await loadEnrollmentStudents();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      } finally {
        submitBtn.disabled = state.capturedFrames.length < 3;
      }
    });

    document.getElementById('deleteBiometricsBtn').addEventListener('click', async () => {
      const studentId = document.getElementById('enrollStudentSelect').value;
      if (!studentId) return SmartAttend.showToast('Select a student first.', 'warning');
      if (!confirm('Permanently delete all stored facial embeddings for this student?')) return;
      try {
        const res = await SmartAttend.apiFetch(`/api/face/student/${studentId}`, { method: 'DELETE' });
        SmartAttend.showToast(res.message, 'success');
        await loadEnrollmentStudents();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });
  }

  // ---------------- FACULTY ----------------
  async function loadFaculty() {
    const res = await SmartAttend.apiFetch('/api/admin/faculty');
    state.faculty = res.faculty || [];
    const tbody = document.getElementById('facultyTableBody');
    tbody.innerHTML = state.faculty.length
      ? state.faculty
          .map(
            (f) => `
            <tr>
              <td class="fw-semibold">${SmartAttend.escapeHtml(f.employee_code)}</td>
              <td>${SmartAttend.escapeHtml(f.full_name)}</td>
              <td>${SmartAttend.escapeHtml(f.department_code)}</td>
              <td>${SmartAttend.escapeHtml(f.designation)}</td>
              <td class="small">${SmartAttend.escapeHtml(f.email)}<br/>${SmartAttend.escapeHtml(f.phone || '')}</td>
              <td><span class="badge bg-primary-subtle text-primary">${f.assigned_subjects}</span></td>
              <td class="text-end text-nowrap">
                <button class="btn btn-sm btn-outline-primary" onclick="AdminApp.openFacultyModal(${f.id})"><i class="bi bi-pencil"></i></button>
                <button class="btn btn-sm btn-outline-danger" onclick="AdminApp.deleteFaculty(${f.id})"><i class="bi bi-trash"></i></button>
              </td>
            </tr>`
          )
          .join('')
      : '<tr><td colspan="7" class="text-center text-muted py-3">No faculty members found.</td></tr>';
  }

  function openFacultyModal(facultyId = null) {
    document.getElementById('facultyForm').reset();
    document.getElementById('facEditId').value = facultyId || '';
    document.getElementById('facultyModalTitle').textContent = facultyId ? 'Edit Faculty' : 'Add Faculty Member';
    document.getElementById('facUsernameWrap').classList.remove('d-none');
    document.getElementById('facUsername').required = true;
    document.getElementById('facPasswordWrap').classList.toggle('d-none', Boolean(facultyId));
    document.getElementById('facPassword').required = !facultyId;

    if (facultyId) {
      const f = state.faculty.find((x) => x.id === facultyId);
      if (f) {
        document.getElementById('facFullName').value = f.full_name;
        document.getElementById('facUsername').value = f.username;
        document.getElementById('facEmpCode').value = f.employee_code;
        document.getElementById('facEmail').value = f.email;
        document.getElementById('facDeptId').value = f.department_id;
        document.getElementById('facDesignation').value = f.designation;
        document.getElementById('facPhone').value = f.phone || '';
      }
    }
    new bootstrap.Modal(document.getElementById('facultyModal')).show();
  }

  async function deleteFaculty(id) {
    if (!confirm('Delete this faculty account?')) return;
    try {
      await SmartAttend.apiFetch(`/api/admin/faculty/${id}`, { method: 'DELETE' });
      SmartAttend.showToast('Faculty deleted.', 'success');
      await loadFaculty();
      await loadReferenceLists();
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  // ---------------- ACADEMICS ----------------
  async function loadAcademics() {
    await loadReferenceLists();
    document.getElementById('departmentsTableBody').innerHTML = state.departments
      .map(
        (d) => `
        <tr>
          <td class="fw-semibold">${SmartAttend.escapeHtml(d.code)}</td>
          <td>${SmartAttend.escapeHtml(d.name)}</td>
          <td class="small text-muted">${d.student_count}S / ${d.faculty_count}F</td>
          <td class="text-end"><button class="btn btn-sm btn-outline-danger py-0" onclick="AdminApp.deleteDept(${d.id})"><i class="bi bi-trash"></i></button></td>
        </tr>`
      )
      .join('');

    document.getElementById('classesTableBody').innerHTML = state.classes
      .map(
        (c) => `
        <tr>
          <td>${SmartAttend.escapeHtml(c.department_code)}</td>
          <td>Sem ${c.semester}</td>
          <td>${SmartAttend.escapeHtml(c.section)}</td>
          <td class="small">${SmartAttend.escapeHtml(c.academic_year)}</td>
          <td class="text-end text-nowrap">
            <button class="btn btn-sm btn-outline-primary py-0" onclick="AdminApp.assignClassSubjects(${c.id})" title="Assign all subjects of this class to its students">
              <i class="bi bi-arrow-repeat"></i>
            </button>
            <button class="btn btn-sm btn-outline-danger py-0" onclick="AdminApp.deleteClass(${c.id})"><i class="bi bi-trash"></i></button>
          </td>
        </tr>`
      )
      .join('');

    document.getElementById('subjectsTableBody').innerHTML = state.subjects
      .map(
        (s) => `
        <tr>
          <td class="fw-semibold">${SmartAttend.escapeHtml(s.code)}</td>
          <td>${SmartAttend.escapeHtml(s.name)}</td>
          <td class="small">${SmartAttend.escapeHtml(s.department_code)} S${s.semester}${SmartAttend.escapeHtml(s.section)}</td>
          <td>${s.faculty_name ? SmartAttend.escapeHtml(s.faculty_name) : '<span class="text-muted">Unassigned</span>'}</td>
          <td class="text-end text-nowrap">
            <button class="btn btn-sm btn-outline-primary py-0" onclick="AdminApp.openSubjectModal(${s.id})"><i class="bi bi-pencil"></i></button>
            <button class="btn btn-sm btn-outline-danger py-0" onclick="AdminApp.deleteSubject(${s.id})"><i class="bi bi-trash"></i></button>
          </td>
        </tr>`
      )
      .join('');
  }

  function openDeptModal() {
    document.getElementById('deptForm').reset();
    new bootstrap.Modal(document.getElementById('deptModal')).show();
  }
  function openClassModal() {
    document.getElementById('classForm').reset();
    new bootstrap.Modal(document.getElementById('classModal')).show();
  }
  function openSubjectModal(subId = null) {
    document.getElementById('subjectForm').reset();
    document.getElementById('subEditId').value = subId || '';
    document.getElementById('subjectModalTitle').textContent = subId ? 'Edit Subject & Faculty' : 'Add Subject';
    if (subId) {
      const s = state.subjects.find((x) => x.id === subId);
      if (s) {
        document.getElementById('subCode').value = s.code;
        document.getElementById('subName').value = s.name;
        document.getElementById('subClassId').value = s.class_id;
        document.getElementById('subFacultyId').value = s.faculty_id || '';
      }
    }
    new bootstrap.Modal(document.getElementById('subjectModal')).show();
  }

  async function deleteDept(id) {
    if (!confirm('Delete department?')) return;
    try { await SmartAttend.apiFetch(`/api/admin/departments/${id}`, { method: 'DELETE' }); await loadAcademics(); }
    catch (err) { SmartAttend.showToast(err.message, 'danger'); }
  }
  async function deleteClass(id) {
    if (!confirm('Delete class?')) return;
    try { await SmartAttend.apiFetch(`/api/admin/classes/${id}`, { method: 'DELETE' }); await loadAcademics(); }
    catch (err) { SmartAttend.showToast(err.message, 'danger'); }
  }
  async function deleteSubject(id) {
    if (!confirm('Delete subject?')) return;
    try { await SmartAttend.apiFetch(`/api/admin/subjects/${id}`, { method: 'DELETE' }); await loadAcademics(); }
    catch (err) { SmartAttend.showToast(err.message, 'danger'); }
  }

  async function assignClassSubjects(classId) {
    const replaceMismatched = document.getElementById('assignReplaceCheck')?.checked || false;
    try {
      const res = await SmartAttend.apiFetch('/api/admin/classes/assign-subjects', {
        method: 'POST',
        body: JSON.stringify({ class_id: classId, replace_mismatched: replaceMismatched }),
      });
      SmartAttend.showToast(res.message, 'success');
      const box = document.getElementById('assignClassResult');
      if (box) box.innerHTML = `<span class="text-success fw-semibold">${SmartAttend.escapeHtml(res.message)}</span>`;
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  // ---------------- ATTENDANCE & REPORTS ----------------
  function attendanceQueryString() {
    const qs = new URLSearchParams();
    const search = document.getElementById('attSearchInput').value.trim();
    const dept = document.getElementById('attDeptFilter').value;
    const sub = document.getElementById('attSubjectFilter').value;
    const status = document.getElementById('attStatusFilter').value;
    const dfrom = document.getElementById('attDateFrom').value;
    const dto = document.getElementById('attDateTo').value;
    if (search) qs.set('search', search);
    if (dept) qs.set('department_id', dept);
    if (sub) qs.set('subject_id', sub);
    if (status) qs.set('status', status);
    if (dfrom) qs.set('date_from', dfrom);
    if (dto) qs.set('date_to', dto);
    return qs.toString();
  }

  async function loadAttendance() {
    const res = await SmartAttend.apiFetch(`/api/admin/attendance?${attendanceQueryString()}`);
    const rows = res.records || [];
    document.getElementById('adminAttendanceBody').innerHTML = rows.length
      ? rows
          .map(
            (r) => `
            <tr>
              <td class="fw-semibold">${SmartAttend.escapeHtml(r.usn)}</td>
              <td>${SmartAttend.escapeHtml(r.student_name)}</td>
              <td>${SmartAttend.escapeHtml(r.subject_code)}</td>
              <td>${SmartAttend.escapeHtml(r.faculty_name)}</td>
              <td class="small">${r.attendance_date} ${r.attendance_time}</td>
              <td>${SmartAttend.statusBadge(r.status)}</td>
              <td class="small">${r.marking_method === 'FACE_RECOGNITION' ? 'Face ML' : 'Manual'}</td>
              <td class="small">${r.similarity_score !== null ? Number(r.similarity_score).toFixed(3) : '-'}</td>
              <td>${r.liveness_passed ? '<span class="badge bg-success-subtle text-success">Live</span>' : '<span class="badge bg-secondary-subtle text-secondary">-</span>'}</td>
              <td class="text-end">
                <button class="btn btn-sm btn-outline-primary py-0" onclick="AdminApp.openCorrectModal(${r.session_id}, ${r.student_id}, '${SmartAttend.escapeHtml(r.usn)}', '${r.status}')">
                  <i class="bi bi-pencil-square"></i>
                </button>
              </td>
            </tr>`
          )
          .join('')
      : '<tr><td colspan="10" class="text-center text-muted py-4">No attendance records match the filters.</td></tr>';
  }

  function downloadReport(fmt) {
    window.location.href = `/api/reports/attendance/${fmt}?${attendanceQueryString()}`;
  }

  function openCorrectModal(sessionId, studentId, usn, curStatus) {
    document.getElementById('corrSessionId').value = sessionId;
    document.getElementById('corrStudentId').value = studentId;
    document.getElementById('corrStudentInfo').textContent = `Student USN: ${usn}`;
    document.getElementById('corrStatus').value = curStatus;
    document.getElementById('corrReason').value = '';
    new bootstrap.Modal(document.getElementById('adminCorrectModal')).show();
  }

  // ---------------- USERS & AUDIT ----------------
  async function loadUsers() {
    const res = await SmartAttend.apiFetch('/api/admin/users');
    const rows = res.users || [];
    document.getElementById('usersTableBody').innerHTML = rows
      .map(
        (u) => `
        <tr>
          <td class="fw-semibold">${SmartAttend.escapeHtml(u.username)}</td>
          <td>${SmartAttend.escapeHtml(u.full_name)}</td>
          <td>${SmartAttend.escapeHtml(u.email)}</td>
          <td><span class="badge bg-primary-subtle text-primary">${u.role}</span></td>
          <td class="small text-muted">${u.last_login_at || 'Never'}</td>
          <td>${u.is_active ? '<span class="badge text-bg-success">Active</span>' : '<span class="badge text-bg-secondary">Disabled</span>'}</td>
          <td class="text-end text-nowrap">
            <button class="btn btn-sm btn-outline-secondary" onclick="AdminApp.toggleUser(${u.id}, ${u.is_active ? 0 : 1})">
              ${u.is_active ? 'Disable' : 'Enable'}
            </button>
            <button class="btn btn-sm btn-outline-primary" onclick="AdminApp.resetPwd(${u.id}, '${SmartAttend.escapeHtml(u.username)}')">Reset Pwd</button>
          </td>
        </tr>`
      )
      .join('');
  }

  async function toggleUser(userId, nextState) {
    try {
      await SmartAttend.apiFetch(`/api/admin/users/${userId}/status`, {
        method: 'PUT',
        body: JSON.stringify({ is_active: Boolean(nextState) }),
      });
      SmartAttend.showToast('User account updated.', 'success');
      loadUsers();
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  async function resetPwd(userId, username) {
    const pwd = prompt(`Enter new password (min 6 chars) for ${username}:`);
    if (!pwd) return;
    try {
      await SmartAttend.apiFetch(`/api/admin/users/${userId}/reset-password`, {
        method: 'POST',
        body: JSON.stringify({ new_password: pwd }),
      });
      SmartAttend.showToast('Password reset successfully.', 'success');
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  async function loadAuditAndSettings() {
    const [aRes, sRes] = await Promise.all([
      SmartAttend.apiFetch('/api/admin/audit-logs'),
      SmartAttend.apiFetch('/api/admin/settings'),
    ]);

    const settingsMap = {};
    (sRes.settings || []).forEach((s) => { settingsMap[s.setting_key] = s.setting_value; });
    document.getElementById('setSimThreshold').value = settingsMap.face_similarity_threshold || '0.45';
    document.getElementById('setDupThreshold').value = settingsMap.duplicate_enrollment_threshold || '0.58';
    document.getElementById('setLivenessScore').value = settingsMap.liveness_min_score || '0.55';
    document.getElementById('setLowAttPct').value = settingsMap.attendance_low_threshold_pct || '75';

    const logs = aRes.audit_logs || [];
    document.getElementById('auditLogsBody').innerHTML = logs
      .map(
        (l) => `
        <tr>
          <td class="small text-nowrap">${l.created_at}</td>
          <td class="small">${SmartAttend.escapeHtml(l.actor_name || 'System')} (${SmartAttend.escapeHtml(l.actor_role || '-')})</td>
          <td><span class="badge bg-light text-dark border">${SmartAttend.escapeHtml(l.action)}</span></td>
          <td class="small">${SmartAttend.escapeHtml(l.target_table)}#${SmartAttend.escapeHtml(l.target_id || '')}</td>
          <td class="small text-muted">${SmartAttend.escapeHtml(l.reason || l.new_value || '')}</td>
        </tr>`
      )
      .join('');
  }

  function bindForms() {
    document.getElementById('studentForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const editId = document.getElementById('stuEditId').value;
      const fd = new FormData();
      fd.append('full_name', document.getElementById('stuFullName').value);
      fd.append('usn', document.getElementById('stuUsn').value);
      fd.append('email', document.getElementById('stuEmail').value);
      fd.append('phone', document.getElementById('stuPhone').value);
      fd.append('department_id', document.getElementById('stuDeptId').value);
      fd.append('semester', document.getElementById('stuSemester').value);
      fd.append('section', document.getElementById('stuSection').value);
      fd.append('academic_year', document.getElementById('stuAcademicYear').value);
      const pwd = document.getElementById('stuPassword').value;
      if (pwd) fd.append('password', pwd);
      const photoFile = document.getElementById('stuPhoto').files[0];
      if (photoFile) fd.append('profile_photo', photoFile);

      try {
        const url = editId ? `/api/admin/students/${editId}` : '/api/admin/students';
        const method = editId ? 'PUT' : 'POST';
        await SmartAttend.apiFetch(url, { method, body: fd });
        bootstrap.Modal.getInstance(document.getElementById('studentModal')).hide();
        SmartAttend.showToast('Student saved successfully.', 'success');
        await loadStudents();
        await loadOverview();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('facultyForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const editId = document.getElementById('facEditId').value;
      const payload = {
        full_name: document.getElementById('facFullName').value,
        username: document.getElementById('facUsername').value,
        employee_code: document.getElementById('facEmpCode').value,
        email: document.getElementById('facEmail').value,
        department_id: Number(document.getElementById('facDeptId').value),
        designation: document.getElementById('facDesignation').value,
        phone: document.getElementById('facPhone').value,
        password: document.getElementById('facPassword').value,
      };
      try {
        await SmartAttend.apiFetch(editId ? `/api/admin/faculty/${editId}` : '/api/admin/faculty', {
          method: editId ? 'PUT' : 'POST',
          body: JSON.stringify(payload),
        });
        bootstrap.Modal.getInstance(document.getElementById('facultyModal')).hide();
        SmartAttend.showToast('Faculty saved.', 'success');
        await loadFaculty();
        await loadReferenceLists();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('assignClassSubjectsForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const box = document.getElementById('assignClassResult');
      try {
        const res = await SmartAttend.apiFetch('/api/admin/classes/assign-subjects', {
          method: 'POST',
          body: JSON.stringify({
            academic_year: document.getElementById('assignYear').value.trim(),
            department_id: Number(document.getElementById('assignDeptId').value),
            semester: Number(document.getElementById('assignSem').value),
            section: document.getElementById('assignSec').value.trim(),
            replace_mismatched: document.getElementById('assignReplaceCheck').checked,
          }),
        });
        SmartAttend.showToast(res.message, 'success');
        if (box) box.innerHTML = `<span class="text-success fw-semibold">${SmartAttend.escapeHtml(res.message)}</span>`;
      } catch (err) {
        if (box) box.innerHTML = `<span class="text-danger fw-semibold">${SmartAttend.escapeHtml(err.message)}</span>`;
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('deptForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await SmartAttend.apiFetch('/api/admin/departments', {
          method: 'POST',
          body: JSON.stringify({
            code: document.getElementById('deptCode').value,
            name: document.getElementById('deptName').value,
            description: document.getElementById('deptDesc').value,
          }),
        });
        bootstrap.Modal.getInstance(document.getElementById('deptModal')).hide();
        SmartAttend.showToast('Department added.', 'success');
        await loadAcademics();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('classForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await SmartAttend.apiFetch('/api/admin/classes', {
          method: 'POST',
          body: JSON.stringify({
            department_id: Number(document.getElementById('clsDeptId').value),
            semester: Number(document.getElementById('clsSem').value),
            section: document.getElementById('clsSec').value,
            academic_year: document.getElementById('clsYear').value,
          }),
        });
        bootstrap.Modal.getInstance(document.getElementById('classModal')).hide();
        SmartAttend.showToast('Class added.', 'success');
        await loadAcademics();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('subjectForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const editId = document.getElementById('subEditId').value;
      try {
        await SmartAttend.apiFetch(editId ? `/api/admin/subjects/${editId}` : '/api/admin/subjects', {
          method: editId ? 'PUT' : 'POST',
          body: JSON.stringify({
            code: document.getElementById('subCode').value,
            name: document.getElementById('subName').value,
            class_id: Number(document.getElementById('subClassId').value),
            faculty_id: document.getElementById('subFacultyId').value ? Number(document.getElementById('subFacultyId').value) : null,
          }),
        });
        bootstrap.Modal.getInstance(document.getElementById('subjectModal')).hide();
        SmartAttend.showToast('Subject saved.', 'success');
        await loadAcademics();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('adminCorrectForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await SmartAttend.apiFetch('/api/admin/attendance/correct', {
          method: 'POST',
          body: JSON.stringify({
            session_id: Number(document.getElementById('corrSessionId').value),
            student_id: Number(document.getElementById('corrStudentId').value),
            status: document.getElementById('corrStatus').value,
            reason: document.getElementById('corrReason').value,
          }),
        });
        bootstrap.Modal.getInstance(document.getElementById('adminCorrectModal')).hide();
        SmartAttend.showToast('Attendance updated & audited.', 'success');
        loadAttendance();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('settingsForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      try {
        await SmartAttend.apiFetch('/api/admin/settings', {
          method: 'PUT',
          body: JSON.stringify({
            face_similarity_threshold: document.getElementById('setSimThreshold').value,
            duplicate_enrollment_threshold: document.getElementById('setDupThreshold').value,
            liveness_min_score: document.getElementById('setLivenessScore').value,
            attendance_low_threshold_pct: document.getElementById('setLowAttPct').value,
          }),
        });
        SmartAttend.showToast('System thresholds updated.', 'success');
        loadAuditAndSettings();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });
  }

  async function init() {
    document.querySelectorAll('#appSidebar .sidebar-link').forEach((btn) => {
      btn.addEventListener('click', () => switchSection(btn.dataset.section));
    });
    bindForms();
    setupEnrollmentControls();
    await loadReferenceLists();
    await loadOverview();
  }

  return {
    init,
    loadOverview,
    loadAnalytics,
    loadStudents,
    resetStudentFilters,
    openStudentModal,
    viewStudent,
    deleteStudent,
    openFacultyModal,
    deleteFaculty,
    openDeptModal,
    openClassModal,
    openSubjectModal,
    deleteDept,
    deleteClass,
    deleteSubject,
    assignClassSubjects,
    loadAttendance,
    downloadReport,
    openCorrectModal,
    toggleUser,
    resetPwd,
  };
})();

document.addEventListener('DOMContentLoaded', () => AdminApp.init());

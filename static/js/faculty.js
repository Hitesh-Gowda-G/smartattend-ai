/* SmartAttend AI - Faculty Dashboard & Live Face Recognition Controller */

window.FacultyApp = (() => {
  const state = {
    subjects: [],
    activeSession: null,
    stream: null,
    scanTimer: null,
    scanning: false,
    soundEnabled: true,
    warmedUp: false,
    recognizedMap: new Map(),
    securityAlerts: [],
    lastAlertAt: {},
    charts: {},
  };

  async function warmupModels() {
    if (state.warmedUp) return;
    try {
      await SmartAttend.apiFetch('/api/face/warmup', { method: 'POST' });
      state.warmedUp = true;
    } catch (_) {
      // ignore warmup errors
    }
  }

  function switchSection(name) {
    document.querySelectorAll('.fac-section').forEach((s) => s.classList.add('d-none'));
    const target = document.getElementById(`sec-${name}`);
    if (target) target.classList.remove('d-none');

    document.querySelectorAll('#appSidebar .sidebar-link').forEach((b) => {
      b.classList.toggle('active', b.dataset.section === name);
    });

    const titles = {
      overview: 'Assigned Subjects & Classes',
      students: 'Students by Subject',
      live: 'Live Face Recognition Session',
      history: 'Attendance History & Manual Corrections',
      analytics: 'Class Attendance Analytics',
    };
    document.getElementById('facPageTitle').textContent = titles[name] || 'Faculty Portal';

    if (name === 'overview') loadOverview();
    if (name === 'students') loadSubjectStudents();
    if (name === 'live') {
      warmupModels();
      if (state.activeSession) refreshRoster();
    }
    if (name === 'history') loadHistory();
    if (name === 'analytics') loadAnalytics();
  }

  async function loadOverview() {
    try {
      const data = await SmartAttend.apiFetch('/api/faculty/overview');
      state.subjects = data.subjects || [];
      state.activeSession = data.active_session || null;

      // Subjects cards
      const subGrid = document.getElementById('facSubjectsGrid');
      subGrid.innerHTML = state.subjects.length
        ? state.subjects
            .map(
              (s) => `
              <div class="col-md-6">
                <div class="border rounded-3 p-3 h-100 bg-light-subtle">
                  <div class="d-flex justify-content-between align-items-start mb-2">
                    <span class="badge bg-primary-subtle text-primary">${SmartAttend.escapeHtml(s.code)}</span>
                    <span class="small text-muted">${s.student_count} Students</span>
                  </div>
                  <h6 class="fw-bold mb-1">${SmartAttend.escapeHtml(s.name)}</h6>
                  <div class="small text-muted mb-3">${SmartAttend.escapeHtml(s.department_code)} &bull; Sem ${s.semester} Sec ${SmartAttend.escapeHtml(s.section)}</div>
                  <div class="d-flex gap-2">
                    <button class="btn btn-outline-primary btn-sm flex-fill" onclick="FacultyApp.viewSubjectStudents(${s.id})">
                      <i class="bi bi-people me-1"></i> Students
                    </button>
                    <button class="btn btn-navy btn-sm flex-fill" onclick="FacultyApp.quickStartSubject(${s.id})">
                      <i class="bi bi-camera-video me-1"></i> Live Session
                    </button>
                  </div>
                </div>
              </div>`
            )
            .join('')
        : '<div class="col-12 text-muted small">No subjects assigned yet.</div>';

      // Classes list
      const clsList = document.getElementById('facClassesList');
      clsList.innerHTML = (data.classes || []).length
        ? data.classes
            .map(
              (c) => `
              <li class="list-group-item d-flex justify-content-between align-items-center px-0">
                <div>
                  <div class="fw-semibold">${SmartAttend.escapeHtml(c.department_name)}</div>
                  <small class="text-muted">Semester ${c.semester} &bull; Section ${SmartAttend.escapeHtml(c.section)}</small>
                </div>
                <span class="badge bg-light text-dark border">${SmartAttend.escapeHtml(c.academic_year)}</span>
              </li>`
            )
            .join('')
        : '<li class="list-group-item text-muted small px-0">No classes assigned.</li>';

      // Populate dropdowns
      const subOpts = state.subjects
        .map((s) => `<option value="${s.id}">${SmartAttend.escapeHtml(s.code)} - ${SmartAttend.escapeHtml(s.name)}</option>`)
        .join('');
      document.getElementById('liveSubjectSelect').innerHTML = subOpts;
      document.getElementById('facHistSubject').innerHTML = `<option value="">All My Subjects</option>${subOpts}`;
      const stuSubEl = document.getElementById('facStuSubjectFilter');
      if (stuSubEl) {
        const prevVal = stuSubEl.value;
        stuSubEl.innerHTML = `<option value="">All My Subjects</option>${subOpts}`;
        stuSubEl.value = prevVal;
      }

      // Sessions history table
      const sessBody = document.getElementById('facSessionsBody');
      sessBody.innerHTML = (data.sessions || []).length
        ? data.sessions
            .map(
              (s) => `
              <tr>
                <td class="fw-semibold">${SmartAttend.escapeHtml(s.session_code)}</td>
                <td>${SmartAttend.escapeHtml(s.subject_code)} - ${SmartAttend.escapeHtml(s.subject_name)}</td>
                <td>${SmartAttend.escapeHtml(s.department_code)} S${s.semester}${SmartAttend.escapeHtml(s.section)}</td>
                <td>${s.session_date}</td>
                <td><span class="badge text-bg-success">${s.present_count || 0}</span> / <span class="badge text-bg-danger">${s.absent_count || 0}</span></td>
                <td>${SmartAttend.statusBadge(s.status)}</td>
                <td class="text-end">
                  ${
                    s.status === 'ACTIVE'
                      ? `<button class="btn btn-sm btn-outline-primary" onclick="FacultyApp.resumeLive(${s.id})">Resume</button>`
                      : `<button class="btn btn-sm btn-outline-secondary" onclick="FacultyApp.viewSessionHistory(${s.id})">View</button>`
                  }
                </td>
              </tr>`
            )
            .join('')
        : '<tr><td colspan="7" class="text-center text-muted py-3">No sessions started yet.</td></tr>';

      syncActiveSessionUI();
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  function syncActiveSessionUI() {
    const startBtn = document.getElementById('startSessionBtn');
    const stopBtn = document.getElementById('stopSessionBtn');
    const camBtn = document.getElementById('activateCamBtn');
    const banner = document.getElementById('activeSessionBanner');

    if (state.activeSession) {
      startBtn.disabled = true;
      stopBtn.disabled = false;
      camBtn.disabled = Boolean(state.stream);
      document.getElementById('liveSubjectSelect').value = state.activeSession.subject_id;
      banner.innerHTML = `<span class="badge text-bg-success me-2">ACTIVE</span> <strong>${SmartAttend.escapeHtml(state.activeSession.session_code)}</strong> &bull; ${SmartAttend.escapeHtml(state.activeSession.subject_code)} (${SmartAttend.escapeHtml(state.activeSession.subject_name)})`;
      refreshRoster();
    } else {
      startBtn.disabled = false;
      stopBtn.disabled = true;
      camBtn.disabled = true;
      banner.innerHTML = '<span class="text-muted">No active attendance session. Select a subject and click Start Session.</span>';
      document.getElementById('liveRosterBody').innerHTML = '';
    }
  }

  function quickStartSubject(subjectId) {
    switchSection('live');
    document.getElementById('liveSubjectSelect').value = subjectId;
  }

  function viewSubjectStudents(subjectId) {
    const sel = document.getElementById('facStuSubjectFilter');
    if (sel) sel.value = String(subjectId);
    switchSection('students');
  }

  async function loadSubjectStudents() {
    try {
      const qs = new URLSearchParams();
      const subId = document.getElementById('facStuSubjectFilter')?.value;
      const search = document.getElementById('facStuSearchInput')?.value.trim();
      if (subId) qs.set('subject_id', subId);
      if (search) qs.set('search', search);

      const res = await SmartAttend.apiFetch(`/api/faculty/students?${qs.toString()}`);
      const rows = res.students || [];
      document.getElementById('facStudentsCountBadge').textContent = `${rows.length} Student${rows.length === 1 ? '' : 's'}`;

      const tbody = document.getElementById('facStudentsBody');
      tbody.innerHTML = rows.length
        ? rows
            .map((r) => {
              let attHtml = '<span class="badge bg-light text-muted border">No sessions yet</span>';
              if (r.total_sessions > 0) {
                const isLow = r.attendance_pct < 75;
                attHtml = `<span class="badge ${isLow ? 'text-bg-danger' : 'text-bg-success'}">${r.attended_sessions}/${r.total_sessions} (${r.attendance_pct}%)</span>`;
              }
              return `
                <tr>
                  <td>
                    <div class="d-flex align-items-center gap-2">
                      ${SmartAttend.renderAvatar(r.profile_photo_path, r.full_name)}
                      <div>
                        <div class="fw-semibold">${SmartAttend.escapeHtml(r.full_name)}</div>
                        <small class="text-muted">${SmartAttend.escapeHtml(r.email)}</small>
                      </div>
                    </div>
                  </td>
                  <td class="fw-semibold">${SmartAttend.escapeHtml(r.usn)}</td>
                  <td><span class="badge bg-primary-subtle text-primary">${SmartAttend.escapeHtml(r.subject_code)}</span> <small class="text-muted">${SmartAttend.escapeHtml(r.subject_name)}</small></td>
                  <td class="small">${SmartAttend.escapeHtml(r.department_code)} &bull; S${r.semester}${SmartAttend.escapeHtml(r.section)}</td>
                  <td class="small">${SmartAttend.escapeHtml(r.phone)}</td>
                  <td>${r.face_enrolled ? '<span class="badge text-bg-success">Enrolled</span>' : '<span class="badge text-bg-secondary">Not Enrolled</span>'}</td>
                  <td>${attHtml}</td>
                </tr>`;
            })
            .join('')
        : '<tr><td colspan="7" class="text-center text-muted py-4">No students found for the selected subject.</td></tr>';
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  function resumeLive(sessionId) {
    switchSection('live');
    refreshRoster();
  }

  function viewSessionHistory(sessionId) {
    switchSection('history');
    loadHistory(sessionId);
  }

  async function refreshRoster() {
    if (!state.activeSession) return;
    try {
      const res = await SmartAttend.apiFetch(`/api/faculty/sessions/${state.activeSession.id}/roster`);
      const rows = res.roster || [];
      document.getElementById('liveRosterBody').innerHTML = rows.length
        ? rows
            .map(
              (r) => `
              <tr>
                <td>
                  <div class="d-flex align-items-center gap-2">
                    ${SmartAttend.renderAvatar(r.profile_photo_path, r.student_name)}
                    <span>${SmartAttend.escapeHtml(r.student_name)}</span>
                  </div>
                </td>
                <td class="fw-semibold">${SmartAttend.escapeHtml(r.usn)}</td>
                <td>${r.face_enrolled ? '<span class="badge bg-info-subtle text-info-emphasis">Enrolled</span>' : '<span class="badge bg-light text-muted">No</span>'}</td>
                <td>${SmartAttend.statusBadge(r.status)}</td>
                <td class="small">${r.marking_method || '-'}</td>
                <td class="small">${r.similarity_score !== null ? Number(r.similarity_score).toFixed(3) : '-'}</td>
                <td class="small">${r.attendance_time || '-'}</td>
                <td class="text-end">
                  <button class="btn btn-sm btn-outline-primary py-0" onclick="FacultyApp.openCorrectModal(${state.activeSession.id}, ${r.student_id}, '${SmartAttend.escapeHtml(r.usn)}', '${r.status}')">
                    <i class="bi bi-pencil"></i>
                  </button>
                </td>
              </tr>`
            )
            .join('')
        : '<tr><td colspan="8" class="text-center text-muted py-3">No enrolled students found for this subject.</td></tr>';
    } catch (err) {
      SmartAttend.showToast(err.message, 'danger');
    }
  }

  function drawFaceBoxes(res) {
    const video = document.getElementById('liveVideo');
    const canvas = document.getElementById('liveOverlay');
    if (!video || !canvas) return;
    canvas.width = res.frame_width || video.videoWidth || 640;
    canvas.height = res.frame_height || video.videoHeight || 480;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    (res.results || []).forEach((item) => {
      let color = '#10b981';
      let label = 'Face';
      if (item.recognition_status === 'SPOOF_SUSPECTED') {
        color = '#ef4444';
        label = 'SPOOF BLOCKED';
      } else if (item.recognition_status === 'VERIFYING_LIVENESS') {
        color = '#0ea5e9';
        label = 'Verifying Liveness...';
      } else if (item.recognition_status === 'UNKNOWN_PERSON') {
        color = '#f59e0b';
        label = `Unknown (sim ${item.similarity_score?.toFixed(2) ?? '-'})`;
      } else if (item.student) {
        label = `${item.student.usn} | ${item.student.full_name} (sim ${item.similarity_score?.toFixed(2)})`;
      }
      SmartAttend.drawHudFace(ctx, canvas.width, canvas.height, item.bbox, label, color, item.kps);
    });
  }

  function updateTelemetryBar(res) {
    const results = res.results || [];
    const liveVerified = results.filter((r) => r.liveness && r.liveness.is_live).length;
    const unknownCount = results.filter((r) => r.recognition_status === 'UNKNOWN_PERSON').length;
    const spoofCount = results.filter((r) => r.recognition_status === 'SPOOF_SUSPECTED').length;

    document.getElementById('statInFrame').textContent = res.faces_detected || 0;
    document.getElementById('statLiveVerified').textContent = liveVerified;
    document.getElementById('statMarkedCount').textContent = state.recognizedMap.size;
    document.getElementById('statUnknownCount').textContent = unknownCount;
    document.getElementById('statSpoofCount').textContent = spoofCount;
    document.getElementById('statLatency').textContent = res.inference_ms ? `${Math.round(res.inference_ms)} ms` : '-- ms';

    const gateBadge = document.getElementById('livenessGateBadge');
    if (spoofCount > 0) {
      gateBadge.className = 'badge text-bg-danger';
      gateBadge.innerHTML = '<i class="bi bi-shield-exclamation me-1"></i> Spoof Blocked';
    } else if (liveVerified > 0) {
      gateBadge.className = 'badge text-bg-success';
      gateBadge.innerHTML = '<i class="bi bi-shield-check me-1"></i> Liveness Verified';
    } else {
      gateBadge.className = 'badge text-bg-light border';
      gateBadge.innerHTML = '<i class="bi bi-shield-check text-primary me-1"></i> Anti-Spoof Gate Ready';
    }
  }

  function renderRecognizedCards(results) {
    const container = document.getElementById('recognizedCardsContainer');
    const nowMs = Date.now();
    let newMark = false;
    let newSpoof = false;

    (results || []).forEach((item) => {
      if (item.student) {
        const key = item.student.id;
        const prev = state.recognizedMap.get(key);
        if (item.recognition_status === 'MARKED_PRESENT' && !prev) {
          newMark = true;
        }
        state.recognizedMap.set(key, {
          student: item.student,
          recognition_status: prev && prev.recognition_status === 'MARKED_PRESENT' ? 'MARKED_PRESENT' : item.recognition_status,
          similarity_score: item.similarity_score,
          threshold: item.threshold,
          liveness_score: item.liveness?.liveness_score,
          time: prev?.time || item.time,
          last_seen: item.time,
          seen_count: (prev?.seen_count || 0) + 1,
        });
      } else if (item.recognition_status === 'SPOOF_SUSPECTED' || item.recognition_status === 'UNKNOWN_PERSON') {
        const alertKey = item.recognition_status;
        if (!state.lastAlertAt[alertKey] || (nowMs - state.lastAlertAt[alertKey]) > 4000) {
          state.lastAlertAt[alertKey] = nowMs;
          if (item.recognition_status === 'SPOOF_SUSPECTED') newSpoof = true;
          state.securityAlerts.unshift({
            status: item.recognition_status,
            livenessStatus: item.liveness?.status || item.recognition_status,
            message: item.message,
            time: item.time,
          });
          state.securityAlerts = state.securityAlerts.slice(0, 8);
        }
      }
    });

    if (newMark && state.soundEnabled) SmartAttend.playTone('success');
    if (newSpoof && state.soundEnabled) SmartAttend.playTone('alert');

    const studentEntries = Array.from(state.recognizedMap.values()).reverse();
    if (!studentEntries.length && !state.securityAlerts.length) {
      container.innerHTML = '<div class="text-muted small py-4 text-center">Waiting for live camera detections...</div>';
      return;
    }

    const stuHtml = studentEntries
      .map(
        (e) => `
        <div class="border rounded-3 p-2 bg-white shadow-sm d-flex align-items-center gap-2">
          ${SmartAttend.renderAvatar(e.student.profile_photo_path, e.student.full_name)}
          <div class="flex-grow-1 min-w-0">
            <div class="d-flex justify-content-between align-items-center">
              <strong class="text-truncate small">${SmartAttend.escapeHtml(e.student.full_name)}</strong>
              ${SmartAttend.statusBadge(e.recognition_status)}
            </div>
            <div class="small text-muted">${SmartAttend.escapeHtml(e.student.usn)} &bull; ${SmartAttend.escapeHtml(e.student.department_code)} &bull; Seen ${e.seen_count}x</div>
            <div class="small text-muted d-flex justify-content-between">
              <span>Sim: ${e.similarity_score?.toFixed(3)} (Thr ${e.threshold}) &bull; Live ${e.liveness_score?.toFixed(2) ?? '-'}</span>
              <span>${SmartAttend.escapeHtml(e.last_seen)}</span>
            </div>
          </div>
        </div>`
      )
      .join('');

    const alertHtml = state.securityAlerts
      .map(
        (a) => `
        <div class="border border-danger-subtle rounded-3 p-2 bg-danger-subtle bg-opacity-25 d-flex align-items-center gap-2">
          <span class="avatar-sm avatar-placeholder bg-danger"><i class="bi bi-exclamation-lg"></i></span>
          <div class="flex-grow-1 min-w-0">
            <div class="d-flex justify-content-between align-items-center">
              <strong class="small">${SmartAttend.escapeHtml(a.status.replace('_', ' '))}</strong>
              ${SmartAttend.statusBadge(a.livenessStatus)}
            </div>
            <div class="small text-muted text-truncate">${SmartAttend.escapeHtml(a.message)}</div>
            <div class="small text-muted">${SmartAttend.escapeHtml(a.time)}</div>
          </div>
        </div>`
      )
      .join('');

    container.innerHTML = stuHtml + alertHtml;
  }

  async function processLiveFrame() {
    if (state.scanning || !state.stream || !state.activeSession) return;
    const video = document.getElementById('liveVideo');
    const b64 = SmartAttend.captureVideoFrame(video, 0.85, 720);
    if (!b64) return;

    state.scanning = true;
    try {
      const res = await SmartAttend.apiFetch('/api/face/recognize-frame', {
        method: 'POST',
        body: JSON.stringify({
          session_id: state.activeSession.id,
          image: b64,
          require_temporal: true,
        }),
      });
      document.getElementById('liveLastScanTime').textContent = res.timestamp || '--:--:--';
      drawFaceBoxes(res);
      renderRecognizedCards(res.results);
      updateTelemetryBar(res);

      const newlyMarked = (res.results || []).some((r) => r.recognition_status === 'MARKED_PRESENT');
      if (newlyMarked) refreshRoster();
    } catch (err) {
      // Keep scanning cleanly unless session closed
      if (err.message.includes('closed')) stopCamera();
    } finally {
      state.scanning = false;
    }
  }

  function stopCamera() {
    if (state.scanTimer) {
      clearInterval(state.scanTimer);
      state.scanTimer = null;
    }
    if (state.stream) {
      state.stream.getTracks().forEach((t) => t.stop());
      state.stream = null;
    }
    const video = document.getElementById('liveVideo');
    video.srcObject = null;
    document.getElementById('liveCamPlaceholder').classList.remove('d-none');
    document.getElementById('activateCamBtn').disabled = !state.activeSession;
    document.getElementById('deactivateCamBtn').disabled = true;
    const canvas = document.getElementById('liveOverlay');
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  }

  function bindLiveControls() {
    document.getElementById('startSessionBtn').addEventListener('click', async () => {
      const subjectId = document.getElementById('liveSubjectSelect').value;
      const notes = document.getElementById('liveSessionNotes').value;
      if (!subjectId) return SmartAttend.showToast('Select a subject first.', 'warning');
      try {
        const res = await SmartAttend.apiFetch('/api/faculty/sessions/start', {
          method: 'POST',
          body: JSON.stringify({ subject_id: Number(subjectId), notes }),
        });
        state.activeSession = res.session;
        SmartAttend.showToast('Attendance session started.', 'success');
        syncActiveSessionUI();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('stopSessionBtn').addEventListener('click', async () => {
      if (!state.activeSession) return;
      if (!confirm('Close this session? Unmarked enrolled students will be marked ABSENT.')) return;
      stopCamera();
      try {
        await SmartAttend.apiFetch(`/api/faculty/sessions/${state.activeSession.id}/stop`, { method: 'POST' });
        SmartAttend.showToast('Session closed and absences finalized.', 'success');
        state.activeSession = null;
        await loadOverview();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });

    document.getElementById('activateCamBtn').addEventListener('click', async () => {
      if (!state.activeSession) return;
      try {
        warmupModels();
        state.stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
        document.getElementById('liveVideo').srcObject = state.stream;
        document.getElementById('liveCamPlaceholder').classList.add('d-none');
        document.getElementById('activateCamBtn').disabled = true;
        document.getElementById('deactivateCamBtn').disabled = false;
        state.scanTimer = setInterval(processLiveFrame, 750);
      } catch (err) {
        SmartAttend.showToast(`Webcam error: ${err.message}`, 'danger');
      }
    });

    document.getElementById('toggleSoundBtn').addEventListener('click', (e) => {
      state.soundEnabled = !state.soundEnabled;
      e.currentTarget.innerHTML = state.soundEnabled
        ? '<i class="bi bi-volume-up"></i> Sound On'
        : '<i class="bi bi-volume-mute"></i> Sound Off';
    });

    document.getElementById('clearFeedBtn').addEventListener('click', () => {
      state.recognizedMap.clear();
      state.securityAlerts = [];
      state.lastAlertAt = {};
      renderRecognizedCards([]);
      document.getElementById('statMarkedCount').textContent = '0';
    });

    document.getElementById('deactivateCamBtn').addEventListener('click', stopCamera);
    document.getElementById('refreshRosterBtn').addEventListener('click', refreshRoster);
  }

  // ---------------- HISTORY & CORRECTIONS ----------------
  function historyQueryString(sessionId = null) {
    const qs = new URLSearchParams();
    const search = document.getElementById('facHistSearch').value.trim();
    const sub = document.getElementById('facHistSubject').value;
    const status = document.getElementById('facHistStatus').value;
    const d = document.getElementById('facHistDate').value;
    if (sessionId) qs.set('session_id', sessionId);
    if (search) qs.set('search', search);
    if (sub) qs.set('subject_id', sub);
    if (status) qs.set('status', status);
    if (d) { qs.set('date_from', d); qs.set('date_to', d); }
    return qs.toString();
  }

  async function loadHistory(sessionId = null) {
    const [attRes, corrRes] = await Promise.all([
      SmartAttend.apiFetch(`/api/faculty/attendance?${historyQueryString(sessionId)}`),
      SmartAttend.apiFetch('/api/faculty/corrections'),
    ]);

    const rows = attRes.records || [];
    document.getElementById('facHistoryBody').innerHTML = rows.length
      ? rows
          .map(
            (r) => `
            <tr>
              <td class="fw-semibold">${SmartAttend.escapeHtml(r.usn)}</td>
              <td>${SmartAttend.escapeHtml(r.student_name)}</td>
              <td>${SmartAttend.escapeHtml(r.subject_code)}</td>
              <td class="small">${r.attendance_date} ${r.attendance_time}</td>
              <td>${SmartAttend.statusBadge(r.status)}</td>
              <td class="small">${r.marking_method === 'FACE_RECOGNITION' ? 'Face ML' : 'Manual'}</td>
              <td class="small text-muted">${SmartAttend.escapeHtml(r.modification_reason || '')}</td>
              <td class="text-end">
                <button class="btn btn-sm btn-outline-primary py-0" onclick="FacultyApp.openCorrectModal(${r.session_id}, ${r.student_id}, '${SmartAttend.escapeHtml(r.usn)}', '${r.status}')">
                  <i class="bi bi-pencil-square"></i>
                </button>
              </td>
            </tr>`
          )
          .join('')
      : '<tr><td colspan="8" class="text-center text-muted py-3">No attendance records found.</td></tr>';

    const corrs = corrRes.corrections || [];
    document.getElementById('facCorrectionsBody').innerHTML = corrs.length
      ? corrs
          .map(
            (c) => `
            <tr>
              <td class="small">${c.created_at}</td>
              <td class="small">Record #${SmartAttend.escapeHtml(c.target_id)}</td>
              <td class="small text-muted">${SmartAttend.escapeHtml(c.old_value || '')}</td>
              <td class="small">${SmartAttend.escapeHtml(c.new_value || '')}</td>
              <td class="small">${SmartAttend.escapeHtml(c.reason || '')}</td>
            </tr>`
          )
          .join('')
      : '<tr><td colspan="5" class="text-center text-muted py-3">No manual corrections recorded.</td></tr>';
  }

  function openCorrectModal(sessionId, studentId, usn, curStatus) {
    document.getElementById('facCorrSessionId').value = sessionId;
    document.getElementById('facCorrStudentId').value = studentId;
    document.getElementById('facCorrInfo').textContent = `Student USN: ${usn}`;
    document.getElementById('facCorrStatus').value = curStatus === 'NOT_MARKED' ? 'PRESENT' : curStatus;
    document.getElementById('facCorrReason').value = '';
    new bootstrap.Modal(document.getElementById('facCorrectModal')).show();
  }

  function downloadReport(fmt) {
    window.location.href = `/api/reports/attendance/${fmt}?${historyQueryString()}`;
  }

  async function loadAnalytics() {
    const data = await SmartAttend.apiFetch('/api/analytics/overview');
    const mk = (key, id, cfg) => {
      if (state.charts[key]) state.charts[key].destroy();
      state.charts[key] = new Chart(document.getElementById(id), cfg);
    };
    mk('daily', 'facChartDaily', {
      type: 'bar',
      data: {
        labels: data.daily.map((d) => d.label),
        datasets: [
          { label: 'Present', data: data.daily.map((d) => d.present_count), backgroundColor: '#1d4ed8' },
          { label: 'Absent', data: data.daily.map((d) => d.absent_count), backgroundColor: '#ef4444' },
        ],
      },
    });
    mk('pie', 'facChartPie', {
      type: 'doughnut',
      data: {
        labels: ['Present', 'Late', 'Absent'],
        datasets: [{ data: [data.present_vs_absent.present, data.present_vs_absent.late, data.present_vs_absent.absent], backgroundColor: ['#10b981', '#f59e0b', '#ef4444'] }],
      },
    });
    mk('sub', 'facChartSubject', {
      type: 'bar',
      data: {
        labels: data.subject_wise.map((s) => s.subject_code),
        datasets: [{ label: 'Attendance %', data: data.subject_wise.map((s) => s.pct), backgroundColor: '#0f294a' }],
      },
      options: { scales: { y: { min: 0, max: 100 } } },
    });
  }

  async function init() {
    document.querySelectorAll('#appSidebar .sidebar-link').forEach((btn) => {
      btn.addEventListener('click', () => switchSection(btn.dataset.section));
    });
    const stuSubFilter = document.getElementById('facStuSubjectFilter');
    if (stuSubFilter) {
      stuSubFilter.addEventListener('change', () => loadSubjectStudents());
    }
    const stuSearchInput = document.getElementById('facStuSearchInput');
    if (stuSearchInput) {
      stuSearchInput.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') loadSubjectStudents();
      });
    }
    bindLiveControls();
    document.getElementById('facCorrectForm').addEventListener('submit', async (e) => {
      e.preventDefault();
      const sid = document.getElementById('facCorrSessionId').value;
      try {
        await SmartAttend.apiFetch(`/api/faculty/sessions/${sid}/correct`, {
          method: 'POST',
          body: JSON.stringify({
            student_id: Number(document.getElementById('facCorrStudentId').value),
            status: document.getElementById('facCorrStatus').value,
            reason: document.getElementById('facCorrReason').value,
          }),
        });
        bootstrap.Modal.getInstance(document.getElementById('facCorrectModal')).hide();
        SmartAttend.showToast('Attendance updated & logged.', 'success');
        if (state.activeSession && Number(sid) === state.activeSession.id) refreshRoster();
        loadHistory();
      } catch (err) {
        SmartAttend.showToast(err.message, 'danger');
      }
    });
    await loadOverview();
  }

  return {
    init,
    quickStartSubject,
    viewSubjectStudents,
    loadSubjectStudents,
    resumeLive,
    viewSessionHistory,
    openCorrectModal,
    loadHistory,
    downloadReport,
  };
})();

document.addEventListener('DOMContentLoaded', () => FacultyApp.init());

/* SmartAttend AI Shared Frontend Utilities */

window.SmartAttend = (() => {
  let audioCtx = null;

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute('content') : '';
  }

  async function apiFetch(url, options = {}) {
    const opts = { ...options };
    const method = (opts.method || 'GET').toUpperCase();
    const headers = new Headers(opts.headers || {});
    headers.set('Accept', 'application/json');

    if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) {
      headers.set('X-CSRFToken', getCsrfToken());
      if (opts.body && !(opts.body instanceof FormData) && !headers.has('Content-Type')) {
        headers.set('Content-Type', 'application/json');
      }
    }
    opts.headers = headers;

    const resp = await fetch(url, opts);
    let payload = {};
    const ctype = resp.headers.get('content-type') || '';
    if (ctype.includes('application/json')) {
      payload = await resp.json();
    } else {
      payload = { message: await resp.text() };
    }

    if (!resp.ok) {
      let errMsg = payload.error || payload.message || `Request failed (${resp.status})`;
      if (resp.status === 400 && /csrf/i.test(errMsg)) {
        errMsg = 'Session security token changed (e.g. you logged in/out in another tab). Please refresh this page (F5).';
      }
      throw new Error(errMsg);
    }
    return payload;
  }

  function showToast(message, type = 'primary') {
    const container = document.getElementById('toastContainer');
    if (!container) return;
    const bgMap = {
      success: 'text-bg-success',
      danger: 'text-bg-danger',
      warning: 'text-bg-warning',
      primary: 'text-bg-primary',
      info: 'text-bg-info',
    };
    const el = document.createElement('div');
    el.className = `toast align-items-center ${bgMap[type] || 'text-bg-primary'} border-0`;
    el.setAttribute('role', 'alert');
    el.innerHTML = `
      <div class="d-flex">
        <div class="toast-body fw-medium">${escapeHtml(message)}</div>
        <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
      </div>
    `;
    container.appendChild(el);
    const toast = new bootstrap.Toast(el, { delay: 3800 });
    toast.show();
    el.addEventListener('hidden.bs.toast', () => el.remove());
  }

  function playTone(kind = 'success') {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtx) audioCtx = new Ctx();
      if (audioCtx.state === 'suspended') audioCtx.resume();
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = kind === 'alert' ? 'sawtooth' : 'sine';
      osc.frequency.setValueAtTime(kind === 'alert' ? 280 : 660, audioCtx.currentTime);
      if (kind === 'success') {
        osc.frequency.exponentialRampToValueAtTime(980, audioCtx.currentTime + 0.12);
      }
      gain.gain.setValueAtTime(0.06, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audioCtx.currentTime + 0.18);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start();
      osc.stop(audioCtx.currentTime + 0.19);
    } catch (_) {
      // Ignore audio errors if blocked by browser autoplay policy
    }
  }

  function drawHudFace(ctx, canvasWidth, canvasHeight, bbox, label, color, kps = null) {
    const [x1, y1, x2, y2] = bbox;
    const w = Math.max(1, x2 - x1);
    const h = Math.max(1, y2 - y1);
    const corner = Math.max(12, Math.min(26, Math.round(Math.min(w, h) * 0.22)));

    // Subtle translucent bounding box
    ctx.strokeStyle = `${color}55`;
    ctx.lineWidth = 1.5;
    ctx.strokeRect(x1, y1, w, h);

    // Crisp HUD corner brackets
    ctx.strokeStyle = color;
    ctx.lineWidth = 3.5;
    ctx.beginPath();
    // Top-left
    ctx.moveTo(x1, y1 + corner); ctx.lineTo(x1, y1); ctx.lineTo(x1 + corner, y1);
    // Top-right
    ctx.moveTo(x2 - corner, y1); ctx.lineTo(x2, y1); ctx.lineTo(x2, y1 + corner);
    // Bottom-right
    ctx.moveTo(x2, y2 - corner); ctx.lineTo(x2, y2); ctx.lineTo(x2 - corner, y2);
    // Bottom-left
    ctx.moveTo(x1 + corner, y2); ctx.lineTo(x1, y2); ctx.lineTo(x1, y2 - corner);
    ctx.stroke();

    // Optional 5-point facial landmarks
    if (Array.isArray(kps)) {
      ctx.fillStyle = color;
      kps.forEach((pt) => {
        if (Array.isArray(pt) && pt.length >= 2) {
          ctx.beginPath();
          ctx.arc(pt[0], pt[1], 2.5, 0, Math.PI * 2);
          ctx.fill();
        }
      });
    }

    // Label pill clamped safely inside canvas boundaries
    if (label) {
      ctx.font = '600 13px Inter, sans-serif';
      const padX = 10;
      const boxH = 24;
      const textW = ctx.measureText(label).width + padX * 2;
      const lx = Math.max(4, Math.min(x1, canvasWidth - textW - 4));
      const ly = y1 >= boxH + 6 ? y1 - boxH - 4 : Math.min(canvasHeight - boxH - 4, y2 + 4);
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.roundRect(lx, ly, textW, boxH, 6);
      ctx.fill();
      ctx.fillStyle = '#ffffff';
      ctx.fillText(label, lx + padX, ly + 16);
    }
  }

  function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function statusBadge(status) {
    const s = String(status || '').toUpperCase();
    if (s === 'PRESENT' || s === 'ACTIVE' || s === 'LIVE' || s === 'MARKED_PRESENT') {
      return `<span class="badge text-bg-success">${escapeHtml(s.replace('_', ' '))}</span>`;
    }
    if (s === 'LATE' || s === 'ALREADY_MARKED' || s === 'PENDING_MOTION' || s === 'VERIFYING_LIVENESS') {
      return `<span class="badge text-bg-warning">${escapeHtml(s.replace('_', ' '))}</span>`;
    }
    if (s === 'ABSENT' || s === 'SPOOF_SUSPECTED' || s === 'CLOSED') {
      return `<span class="badge text-bg-danger">${escapeHtml(s.replace('_', ' '))}</span>`;
    }
    return `<span class="badge text-bg-secondary">${escapeHtml(s.replace('_', ' '))}</span>`;
  }

  function renderAvatar(photoPath, name, sizeClass = 'avatar-sm') {
    if (photoPath) {
      return `<img src="${escapeHtml(photoPath)}" alt="${escapeHtml(name)}" class="${sizeClass}" />`;
    }
    const initials = String(name || '?')
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase() || '')
      .join('');
    return `<span class="${sizeClass} avatar-placeholder">${escapeHtml(initials || '?')}</span>`;
  }

  function setupSidebarToggle() {
    const sidebar = document.getElementById('appSidebar');
    const backdrop = document.getElementById('sidebarBackdrop');
    const toggleBtn = document.getElementById('sidebarToggleBtn');
    if (!sidebar || !backdrop || !toggleBtn) return;

    const closeSidebar = () => {
      sidebar.classList.remove('open');
      backdrop.classList.remove('show');
    };
    toggleBtn.addEventListener('click', () => {
      sidebar.classList.toggle('open');
      backdrop.classList.toggle('show');
    });
    backdrop.addEventListener('click', closeSidebar);
    sidebar.querySelectorAll('.sidebar-link').forEach((link) => {
      link.addEventListener('click', () => {
        if (window.innerWidth < 992) closeSidebar();
      });
    });
  }

  function captureVideoFrame(videoEl, quality = 0.88, maxWidth = 800) {
    if (!videoEl || !videoEl.videoWidth || !videoEl.videoHeight) return null;
    const scale = videoEl.videoWidth > maxWidth ? maxWidth / videoEl.videoWidth : 1;
    const canvas = document.createElement('canvas');
    canvas.width = Math.round(videoEl.videoWidth * scale);
    canvas.height = Math.round(videoEl.videoHeight * scale);
    const ctx = canvas.getContext('2d');
    ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL('image/jpeg', quality);
  }

  async function logout() {
    try {
      await apiFetch('/api/auth/logout', { method: 'POST' });
    } catch (_) {
      // fallback redirect
    }
    window.location.href = '/login';
  }

  return {
    apiFetch,
    showToast,
    playTone,
    drawHudFace,
    escapeHtml,
    statusBadge,
    renderAvatar,
    setupSidebarToggle,
    captureVideoFrame,
    logout,
  };
})();

document.addEventListener('DOMContentLoaded', () => {
  SmartAttend.setupSidebarToggle();
});

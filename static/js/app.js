// ========================================
// botyaratools — Frontend JavaScript
// ========================================

// ========== Socket.IO ==========
let socket = null;

try {
    socket = io({
        transports: ['websocket', 'polling'],
        reconnection: true,
        reconnectionAttempts: 10,
        reconnectionDelay: 1000
    });

    socket.on('connect', () => {
        console.log('🔌 WebSocket подключён');
        socket.emit('join', {});
        loadActiveTasks();
    });

    socket.on('disconnect', () => {
        console.log('❌ WebSocket отключён');
    });

    socket.on('connect_error', (err) => {
        console.warn('WebSocket ошибка:', err.message);
    });
} catch (e) {
    console.warn('Socket.IO не доступен:', e);
}


// ========== Global State ==========
const activeTasks = {};
const activeToasts = {};
const countdownIntervals = {};

function getDismissed() {
    try {
        return new Set(JSON.parse(sessionStorage.getItem('dismissedToasts') || '[]'));
    } catch (e) {
        return new Set();
    }
}

function addDismissed(logId) {
    const set = getDismissed();
    set.add(String(logId));
    try {
        sessionStorage.setItem('dismissedToasts', JSON.stringify([...set]));
    } catch (e) {}
}

function isDismissed(logId) {
    return getDismissed().has(String(logId));
}


// ========== Socket Events ==========
if (socket) {
    socket.on('task_progress', (data) => {
        if (data && data.task_id) {
            updateTaskCard(data.task_id, data);
            if (data.log_id) {
                updateGlobalToast(data.log_id, data);
            }
        }
    });

    socket.on('task_cancelled', (data) => {
        if (data && data.log_id) {
            removeToast(data.log_id);
        }
    });
}


// ========== Load Active Tasks ==========
function loadActiveTasks() {
    fetch('/api/active-tasks')
        .then(r => {
            if (!r.ok) return [];
            return r.json();
        })
        .then(tasks => {
            if (!tasks || !tasks.length) return;

            tasks.forEach(task => {
                if (isDismissed(task.log_id)) return;
                if (activeToasts[task.log_id]) return;

                if (task.status === 'done' && task.download_url) {
                    updateGlobalToast(task.log_id, {
                        status: 'done',
                        message: '✅ Готово!',
                        title: task.title,
                        percent: 100,
                        download_url: task.download_url,
                        filename: task.filename,
                        file_size: task.file_size ? formatFileSize(task.file_size) : '',
                        expires_in: task.expires_in,
                        log_id: task.log_id
                    });
                } else if (task.progress) {
                    updateGlobalToast(task.log_id, task.progress);
                } else {
                    updateGlobalToast(task.log_id, {
                        status: task.status,
                        message: task.status === 'queued' ? '⏳ В очереди...' : '🔄 Обработка...',
                        title: task.title,
                        percent: task.status === 'queued' ? 0 : 50,
                        log_id: task.log_id
                    });
                }
            });
        })
        .catch(() => {});
}

function formatFileSize(bytes) {
    if (!bytes) return '';
    const units = ['Б', 'КБ', 'МБ', 'ГБ'];
    let i = 0;
    let size = bytes;
    while (size >= 1024 && i < units.length - 1) {
        size /= 1024;
        i++;
    }
    return `${size.toFixed(1)} ${units[i]}`;
}


// ========== Global Toast System ==========
function updateGlobalToast(logId, data) {
    const container = document.getElementById('globalToasts');
    if (!container) return;

    logId = String(logId);

    if (isDismissed(logId)) return;

    if (data.status === 'error') {
        removeToast(logId);
        showErrorToast(data.title || 'Ошибка', data.message);
        return;
    }

    let toast = activeToasts[logId];

    if (!toast) {
        toast = document.createElement('div');
        toast.className = 'toast';
        toast.id = `toast-${logId}`;
        toast.dataset.logId = logId;
        container.appendChild(toast);
        activeToasts[logId] = toast;
    }

    if (data.log_id && !toast.dataset.logId) {
        toast.dataset.logId = data.log_id;
    }

    if (data.task_id) {
        toast.dataset.taskId = data.task_id;
    }

    const statusIcons = {
        'queued': '⏳',
        'info': '📋',
        'downloading': '⬇️',
        'processing': '🔄',
        'done': '✅'
    };

    const icon = statusIcons[data.status] || '🔄';
    const title = (data.title || 'Задача').substring(0, 40);
    const percent = Math.min(data.percent || 0, 100);
    const fillClass = data.status === 'done' ? 'done' : '';

    let actionsHtml = '';

    if (data.status === 'done' && data.download_url) {
        actionsHtml = `
            <div class="toast-actions">
                <a href="${escapeAttr(data.download_url)}" class="toast-btn toast-btn-download" download>📥 Скачать</a>
                <button class="toast-btn" onclick="removeToast('${logId}')">✕ Закрыть</button>
            </div>
        `;

        if (!toast.dataset.autoRemoveSet) {
            toast.dataset.autoRemoveSet = 'true';
            setTimeout(() => removeToast(logId), 30000);
        }

    } else if (['queued', 'downloading', 'processing', 'info'].includes(data.status) && logId) {
        // Карточка задачи ищется по task_id, а не по log_id
        const cancelTaskId = toast.dataset.taskId || logId;
        actionsHtml = `
            <div class="toast-actions">
                <button class="toast-btn toast-btn-cancel" onclick="cancelTask(${logId}, '${cancelTaskId}')">✕ Отмена</button>
            </div>
        `;
    }

    let detailsHtml = '';
    if (data.speed && data.speed !== '?') detailsHtml += `${escapeHtml(data.speed)} `;
    if (data.eta && data.eta !== '?' && data.eta !== 'Неизвестно') detailsHtml += `· ETA ${escapeHtml(data.eta)} `;
    if (data.downloaded && data.total) detailsHtml += `· ${escapeHtml(data.downloaded)}/${escapeHtml(data.total)}`;

    toast.innerHTML = `
        <div class="toast-header">
            <span class="toast-title">${icon} ${escapeHtml(title)}</span>
            <button class="toast-close" onclick="removeToast('${logId}')">×</button>
        </div>
        ${data.message ? `<div class="toast-message">${escapeHtml(data.message)}</div>` : ''}
        ${detailsHtml ? `<div class="toast-message">${detailsHtml}</div>` : ''}
        <div class="toast-progress">
            <div class="toast-progress-fill ${fillClass}" style="width: ${percent}%"></div>
        </div>
        ${actionsHtml}
    `;
}

function showErrorToast(title, message) {
    const container = document.getElementById('globalToasts');
    if (!container) return;

    const toast = document.createElement('div');
    toast.className = 'toast';
    toast.style.borderColor = 'rgba(248, 113, 113, 0.3)';
    toast.innerHTML = `
        <div class="toast-header">
            <span class="toast-title">❌ ${escapeHtml((title || '').substring(0, 40))}</span>
            <button class="toast-close" onclick="this.closest('.toast').remove()">×</button>
        </div>
        <div class="toast-message" style="color: var(--error)">${escapeHtml(message || '')}</div>
    `;
    container.appendChild(toast);

    setTimeout(() => {
        if (toast.parentElement) {
            toast.classList.add('removing');
            setTimeout(() => toast.remove(), 300);
        }
    }, 8000);
}

function removeToast(logId) {
    logId = String(logId);
    addDismissed(logId);

    const toast = activeToasts[logId];
    if (toast) {
        toast.classList.add('removing');
        setTimeout(() => {
            if (toast.parentElement) toast.remove();
            delete activeToasts[logId];
        }, 300);
    }
}


// ========== Cancel Task ==========
function cancelTask(logId, taskId) {
    if (!confirm('Отменить задачу?')) return;

    fetch(`/api/cancel/${logId}`, { method: 'POST' })
        .then(r => r.json())
        .then(data => {
            if (data.message) {
                showFlash('Задача отменена', 'info');
                removeToast(String(logId));

                const card = document.getElementById(`task-${taskId}`);
                if (card) {
                    card.innerHTML = buildTaskCardHTML(taskId, {
                        status: 'error',
                        message: '🚫 Отменено пользователем',
                        percent: 0,
                        title: 'Отменено'
                    });
                }
            } else if (data.error) {
                showFlash(data.error, 'error');
            }
        })
        .catch(err => showFlash('Ошибка отмены: ' + err.message, 'error'));
}


// ========== Sidebar ==========
function toggleSidebar() {
    const sidebar = document.getElementById('sidebar');
    const overlay = document.getElementById('sidebarOverlay');
    if (sidebar) sidebar.classList.toggle('open');
    if (overlay) overlay.classList.toggle('show');
}

window.addEventListener('resize', () => {
    if (window.innerWidth > 768) {
        const sidebar = document.getElementById('sidebar');
        const overlay = document.getElementById('sidebarOverlay');
        if (sidebar) sidebar.classList.remove('open');
        if (overlay) overlay.classList.remove('show');
    }
});


// ========== Theme ==========
function setTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    document.querySelectorAll('.theme-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.theme === theme);
    });
    fetch('/api/settings/theme', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ theme })
    }).catch(console.error);
}

document.addEventListener('DOMContentLoaded', () => {
    const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
    document.querySelectorAll('.theme-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.theme === currentTheme);
    });
});


// ========== Download Video ==========
function startDownload() {
    const urlInput = document.getElementById('videoUrl');
    const presetSelect = document.getElementById('videoPreset');
    if (!urlInput || !presetSelect) return;

    const url = urlInput.value.trim();
    const preset = presetSelect.value;

    if (!url) {
        showFlash('Вставьте ссылку на видео!', 'error');
        urlInput.focus();
        return;
    }

    if (!url.startsWith('http://') && !url.startsWith('https://')) {
        showFlash('Ссылка должна начинаться с http:// или https://', 'error');
        urlInput.focus();
        return;
    }

    const embedSubsEl = document.getElementById('embedSubs');
    const embedThumbEl = document.getElementById('embedThumb');
    const embedSubs = embedSubsEl ? embedSubsEl.checked : false;
    const embedThumb = embedThumbEl ? embedThumbEl.checked : true;

    const btn = document.getElementById('downloadBtn');
    btn.disabled = true;
    btn.innerHTML = '<span class="spinner"></span> Добавление...';

    fetch('/api/download/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            url: url,
            preset: preset,
            embed_subs: embedSubs,
            embed_thumb: embedThumb
        })
    })
    .then(response => {
        if (!response.ok) {
            return response.json().then(data => {
                throw new Error(data.error || `HTTP ошибка ${response.status}`);
            });
        }
        return response.json();
    })
    .then(data => {
        if (data.error) {
            showFlash(data.error, 'error');
        } else {
            createTaskCard(data.task_id, {
                status: 'queued',
                message: '⏳ В очереди...',
                percent: 0,
                title: url,
                log_id: data.log_id
            });
            activeTasks[data.task_id] = data.log_id;
            urlInput.value = '';
            urlInput.focus();
        }
    })
    .catch(err => {
        showFlash('Ошибка: ' + err.message, 'error');
    })
    .finally(() => {
        btn.disabled = false;
        btn.innerHTML = '⬇️ Скачать';
    });
}

function onDownloadPresetChange() {
    const preset = document.getElementById('videoPreset').value;
    const subsCheck = document.getElementById('embedSubs');
    const thumbCheck = document.getElementById('embedThumb');
    const isAudio = preset.startsWith('audio_');
    const isSubs = preset === 'subs_only';
    const isThumb = preset === 'thumbnail';

    const subsLabel = subsCheck ? subsCheck.closest('.checkbox-label') : null;
    if (subsLabel) {
        subsLabel.style.display = (isAudio || isThumb) ? 'none' : '';
    }
    const thumbLabel = thumbCheck ? thumbCheck.closest('.checkbox-label') : null;
    if (thumbLabel) {
        thumbLabel.style.display = (isSubs) ? 'none' : '';
    }
}

document.addEventListener('DOMContentLoaded', () => {
    const urlInput = document.getElementById('videoUrl');
    if (urlInput) {
        urlInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                startDownload();
            }
        });
    }

    const musicInput = document.getElementById('musicQuery');
    if (musicInput) {
        musicInput.addEventListener('keypress', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                startMusicSearch();
            }
        });
    }
});


// ========== Compress Video ==========
let selectedFile = null;

document.addEventListener('DOMContentLoaded', () => {
    const uploadZone = document.getElementById('uploadZone');
    const fileInput = document.getElementById('fileInput');
    if (!uploadZone || !fileInput) return;

    ['dragenter', 'dragover'].forEach(eventName => {
        uploadZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            uploadZone.classList.add('dragover');
        });
    });

    ['dragleave', 'drop'].forEach(eventName => {
        uploadZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            uploadZone.classList.remove('dragover');
        });
    });

    uploadZone.addEventListener('drop', (e) => {
        if (e.dataTransfer.files.length > 0) {
            handleFileSelect(e.dataTransfer.files[0]);
        }
    });

    fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            handleFileSelect(e.target.files[0]);
        }
    });
});

function handleFileSelect(file) {
    const ext = file.name.split('.').pop().toLowerCase();
    const allowedExtensions = [
        'mp4', 'avi', 'mkv', 'mov', 'wmv', 'flv',
        'webm', 'mpeg', 'mpg', 'm4v', '3gp'
    ];

    if (!allowedExtensions.includes(ext)) {
        showFlash(`Формат .${ext} не поддерживается!`, 'error');
        return;
    }

    const maxSize = 5 * 1024 * 1024 * 1024;
    if (file.size > maxSize) {
        showFlash('Файл больше 5 ГБ!', 'error');
        return;
    }

    if (file.size === 0) {
        showFlash('Файл пустой!', 'error');
        return;
    }

    selectedFile = file;

    const fileInfo = document.getElementById('fileInfo');
    const compressBtn = document.getElementById('compressBtn');

    const sizeMB = (file.size / 1024 / 1024).toFixed(1);
    const sizeGB = (file.size / 1024 / 1024 / 1024).toFixed(2);
    const sizeDisplay = file.size > 1024 * 1024 * 1024
        ? `${sizeGB} ГБ`
        : `${sizeMB} МБ`;

    fileInfo.innerHTML = `
        <strong>📎 ${escapeHtml(file.name)}</strong>
        Размер: ${sizeDisplay} · Формат: ${ext.toUpperCase()}
    `;
    fileInfo.style.display = 'block';

    if (compressBtn) {
        compressBtn.disabled = false;
    }
}

function onPresetChange() {
    const presetEl = document.getElementById('compressPreset');
    const customGroup = document.getElementById('customSizeGroup');
    if (presetEl && customGroup) {
        customGroup.style.display = presetEl.value === 'custom_size' ? 'block' : 'none';
    }
}

function startCompress() {
    if (!selectedFile) {
        showFlash('Выберите файл!', 'error');
        return;
    }

    const presetEl = document.getElementById('compressPreset');
    const formatEl = document.getElementById('outputFormat');
    const speedEl = document.getElementById('encodeSpeed');
    const removeAudioEl = document.getElementById('removeAudio');
    const fastStartEl = document.getElementById('fastStart');
    const maxFpsEl = document.getElementById('maxFps');

    const preset = presetEl ? presetEl.value : 'medium';
    const outputFormat = formatEl ? formatEl.value : 'mp4';
    const encodeSpeed = speedEl ? speedEl.value : 'medium';
    const removeAudio = removeAudioEl ? removeAudioEl.checked : false;
    const fastStart = fastStartEl ? fastStartEl.checked : true;
    const maxFps = maxFpsEl ? maxFpsEl.value : '0';

    let targetSize = null;

    if (preset === 'custom_size') {
        const targetEl = document.getElementById('targetSize');
        targetSize = targetEl ? targetEl.value : null;
        if (!targetSize || parseFloat(targetSize) <= 0) {
            showFlash('Укажите целевой размер в МБ!', 'error');
            return;
        }
    }

    const btn = document.getElementById('compressBtn');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner"></span> Загрузка файла на сервер...';
    }

    const formData = new FormData();
    formData.append('file', selectedFile);
    formData.append('preset', preset);
    formData.append('format', outputFormat);
    formData.append('encode_speed', encodeSpeed);
    formData.append('remove_audio', removeAudio ? '1' : '0');
    formData.append('fast_start', fastStart ? '1' : '0');
    formData.append('max_fps', maxFps);
    if (targetSize) {
        formData.append('target_size', targetSize);
    }

    fetch('/api/compress/start', {
        method: 'POST',
        body: formData
    })
    .then(response => {
        if (!response.ok) {
            return response.json().then(data => {
                throw new Error(data.error || `HTTP ошибка ${response.status}`);
            });
        }
        return response.json();
    })
    .then(data => {
        if (data.error) {
            showFlash(data.error, 'error');
            if (btn) {
                btn.disabled = false;
                btn.innerHTML = '🗜️ Сжать видео';
            }
            return;
        }

        createTaskCard(data.task_id, {
            status: 'queued',
            message: `⏳ Загружено (${data.original_size}), начинаю обработку...`,
            percent: 5,
            title: selectedFile.name,
            log_id: data.log_id
        });
        activeTasks[data.task_id] = data.log_id;

        selectedFile = null;
        const fileInfo = document.getElementById('fileInfo');
        const fileInput = document.getElementById('fileInput');
        if (fileInfo) fileInfo.style.display = 'none';
        if (fileInput) fileInput.value = '';
        if (btn) {
            btn.disabled = true;
            btn.innerHTML = '🗜️ Сжать видео';
        }
    })
    .catch(err => {
        showFlash('Ошибка: ' + err.message, 'error');
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '🗜️ Сжать видео';
        }
    });
}


// ========== Music Search ==========
function startMusicSearch() {
    const queryInput = document.getElementById('musicQuery');
    if (!queryInput) return;

    const query = queryInput.value.trim();

    if (!query) {
        showFlash('Введите название песни!', 'error');
        queryInput.focus();
        return;
    }

    const btn = document.getElementById('searchBtn');
    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner"></span> Поиск...';
    }

    fetch('/api/music/search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: query })
    })
    .then(response => {
        if (!response.ok) {
            return response.json().then(data => {
                throw new Error(data.error || `HTTP ошибка ${response.status}`);
            });
        }
        return response.json();
    })
    .then(data => {
        if (data.error) {
            showFlash(data.error, 'error');
        } else {
            createTaskCard(data.task_id, {
                status: 'queued',
                message: `🔍 Ищу: "${query}"...`,
                percent: 0,
                title: `Поиск: ${query}`,
                log_id: data.log_id
            });
            activeTasks[data.task_id] = data.log_id;
            queryInput.value = '';
        }
    })
    .catch(err => {
        showFlash('Ошибка: ' + err.message, 'error');
    })
    .finally(() => {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '🔍 Найти';
        }
    });
}


// ========== Custom Music Player ==========
let playerState = {
    isPlaying: false,
    isMuted: false,
    volume: parseFloat(localStorage.getItem('playerVolume') || '1'),
    previousVolume: 1,
    isDraggingProgress: false,
    isDraggingVolume: false
};

document.addEventListener('DOMContentLoaded', () => {
    const audio = document.getElementById('audioPlayer');
    if (!audio) return;

    audio.volume = playerState.volume;
    updateVolumeUI(playerState.volume);

    audio.addEventListener('timeupdate', () => {
        if (playerState.isDraggingProgress) return;
        updateProgressUI();
    });

    audio.addEventListener('loadedmetadata', () => {
        updateProgressUI();
    });

    audio.addEventListener('ended', () => {
        playerState.isPlaying = false;
        const btn = document.getElementById('playerPlayBtn');
        if (btn) btn.textContent = '▶️';
    });

    audio.addEventListener('error', () => {
        playerState.isPlaying = false;
        const btn = document.getElementById('playerPlayBtn');
        if (btn) btn.textContent = '▶️';
        showFlash('Ошибка воспроизведения', 'error');
    });

    // Drag прогресса
    const progressBar = document.getElementById('playerProgress');
    if (progressBar) {
        progressBar.addEventListener('mousedown', (e) => {
            playerState.isDraggingProgress = true;
            seekPlayer(e);
            document.addEventListener('mousemove', onProgressDrag);
            document.addEventListener('mouseup', onProgressDragEnd);
        });

        progressBar.addEventListener('touchstart', (e) => {
            playerState.isDraggingProgress = true;
            seekPlayerTouch(e);
            document.addEventListener('touchmove', onProgressDragTouch);
            document.addEventListener('touchend', onProgressDragEndTouch);
        });
    }

    // Drag громкости
    const volumeBar = document.getElementById('playerVolume');
    if (volumeBar) {
        volumeBar.addEventListener('mousedown', (e) => {
            playerState.isDraggingVolume = true;
            setVolume(e);
            document.addEventListener('mousemove', onVolumeDrag);
            document.addEventListener('mouseup', onVolumeDragEnd);
        });

        volumeBar.addEventListener('touchstart', (e) => {
            playerState.isDraggingVolume = true;
            setVolumeTouch(e);
            document.addEventListener('touchmove', onVolumeDragTouch);
            document.addEventListener('touchend', onVolumeDragEndTouch);
        });
    }
});

function playTrack(btn) {
    const streamUrl = btn.dataset.stream;
    const title = btn.dataset.title;
    const artist = btn.dataset.artist;
    const thumb = btn.dataset.thumb;

    const playerContainer = document.getElementById('playerContainer');
    const audio = document.getElementById('audioPlayer');

    if (!playerContainer || !audio) return;

    playerContainer.style.display = 'block';

    audio.src = streamUrl;
    audio.volume = playerState.volume;

    const playerTitle = document.getElementById('playerTitle');
    const playerArtist = document.getElementById('playerArtist');
    const playerThumb = document.getElementById('playerThumb');

    if (playerTitle) playerTitle.textContent = title || 'Неизвестно';
    if (playerArtist) playerArtist.textContent = artist || '';

    if (playerThumb) {
        if (thumb) {
            playerThumb.src = thumb;
            playerThumb.style.display = 'block';
        } else {
            playerThumb.style.display = 'none';
        }
    }

    const fill = document.getElementById('playerProgressFill');
    const currentTime = document.getElementById('playerCurrentTime');
    const duration = document.getElementById('playerDuration');
    if (fill) fill.style.width = '0%';
    if (currentTime) currentTime.textContent = '0:00';
    if (duration) duration.textContent = '0:00';

    audio.play().then(() => {
        playerState.isPlaying = true;
        const playBtn = document.getElementById('playerPlayBtn');
        if (playBtn) playBtn.textContent = '⏸️';
    }).catch(err => {
        console.warn('Autoplay заблокирован:', err);
        playerState.isPlaying = false;
    });

    playerContainer.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
}

function togglePlay() {
    const audio = document.getElementById('audioPlayer');
    if (!audio || !audio.src) return;

    if (playerState.isPlaying) {
        audio.pause();
        playerState.isPlaying = false;
        document.getElementById('playerPlayBtn').textContent = '▶️';
    } else {
        audio.play().then(() => {
            playerState.isPlaying = true;
            document.getElementById('playerPlayBtn').textContent = '⏸️';
        }).catch(() => {});
    }
}

function toggleMute() {
    const audio = document.getElementById('audioPlayer');
    if (!audio) return;

    if (playerState.isMuted) {
        playerState.isMuted = false;
        audio.volume = playerState.previousVolume;
        playerState.volume = playerState.previousVolume;
        updateVolumeUI(playerState.volume);
        document.getElementById('playerMuteBtn').textContent = getVolumeIcon(playerState.volume);
    } else {
        playerState.isMuted = true;
        playerState.previousVolume = playerState.volume;
        audio.volume = 0;
        updateVolumeUI(0);
        document.getElementById('playerMuteBtn').textContent = '🔇';
    }
}

// Progress
function seekPlayer(e) {
    const audio = document.getElementById('audioPlayer');
    const bar = document.getElementById('playerProgress');
    if (!audio || !bar || !audio.duration) return;

    const rect = bar.getBoundingClientRect();
    const percent = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    audio.currentTime = percent * audio.duration;
    updateProgressUI();
}

function seekPlayerTouch(e) {
    const touch = e.touches[0];
    seekPlayer({ clientX: touch.clientX });
}

function onProgressDrag(e) {
    if (playerState.isDraggingProgress) seekPlayer(e);
}

function onProgressDragTouch(e) {
    if (playerState.isDraggingProgress) seekPlayerTouch(e);
}

function onProgressDragEnd() {
    playerState.isDraggingProgress = false;
    document.removeEventListener('mousemove', onProgressDrag);
    document.removeEventListener('mouseup', onProgressDragEnd);
}

function onProgressDragEndTouch() {
    playerState.isDraggingProgress = false;
    document.removeEventListener('touchmove', onProgressDragTouch);
    document.removeEventListener('touchend', onProgressDragEndTouch);
}

function updateProgressUI() {
    const audio = document.getElementById('audioPlayer');
    if (!audio) return;

    const fill = document.getElementById('playerProgressFill');
    const currentTimeEl = document.getElementById('playerCurrentTime');
    const durationEl = document.getElementById('playerDuration');

    const current = audio.currentTime || 0;
    const duration = audio.duration || 0;

    if (fill) {
        const percent = duration > 0 ? (current / duration * 100) : 0;
        fill.style.width = `${percent}%`;
    }

    if (currentTimeEl) {
        currentTimeEl.textContent = formatTime(current);
    }

    if (durationEl) {
        durationEl.textContent = duration > 0 ? formatTime(duration) : '0:00';
    }
}

// Volume
function setVolume(e) {
    const audio = document.getElementById('audioPlayer');
    const bar = document.getElementById('playerVolume');
    if (!audio || !bar) return;

    const rect = bar.getBoundingClientRect();
    const percent = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));

    audio.volume = percent;
    playerState.volume = percent;
    playerState.isMuted = false;

    updateVolumeUI(percent);
    saveVolume(percent);
}

function setVolumeTouch(e) {
    const touch = e.touches[0];
    setVolume({ clientX: touch.clientX });
}

function onVolumeDrag(e) {
    if (playerState.isDraggingVolume) setVolume(e);
}

function onVolumeDragTouch(e) {
    if (playerState.isDraggingVolume) setVolumeTouch(e);
}

function onVolumeDragEnd() {
    playerState.isDraggingVolume = false;
    document.removeEventListener('mousemove', onVolumeDrag);
    document.removeEventListener('mouseup', onVolumeDragEnd);
}

function onVolumeDragEndTouch() {
    playerState.isDraggingVolume = false;
    document.removeEventListener('touchmove', onVolumeDragTouch);
    document.removeEventListener('touchend', onVolumeDragEndTouch);
}

function updateVolumeUI(percent) {
    const fill = document.getElementById('playerVolumeFill');
    const percentEl = document.getElementById('playerVolumePercent');
    const muteBtn = document.getElementById('playerMuteBtn');

    if (fill) fill.style.width = `${percent * 100}%`;
    if (percentEl) percentEl.textContent = `${Math.round(percent * 100)}%`;
    if (muteBtn && !playerState.isMuted) muteBtn.textContent = getVolumeIcon(percent);
}

function saveVolume(percent) {
    try {
        localStorage.setItem('playerVolume', String(percent));
    } catch (e) {}
}

function getVolumeIcon(percent) {
    if (percent === 0) return '🔇';
    if (percent < 0.33) return '🔈';
    if (percent < 0.66) return '🔉';
    return '🔊';
}

function formatTime(seconds) {
    if (!seconds || isNaN(seconds)) return '0:00';
    seconds = Math.floor(seconds);
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;

    if (h > 0) {
        return `${h}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    }
    return `${m}:${s.toString().padStart(2, '0')}`;
}


// ========== Task Card Management ==========
function createTaskCard(taskId, data) {
    const container = document.getElementById('tasksContainer');
    if (!container) return;

    const existing = document.getElementById(`task-${taskId}`);
    if (existing) {
        existing.innerHTML = buildTaskCardHTML(taskId, data);
        return;
    }

    const card = document.createElement('div');
    card.className = 'task-card';
    card.id = `task-${taskId}`;
    card.innerHTML = buildTaskCardHTML(taskId, data);
    container.prepend(card);
}

function updateTaskCard(taskId, data) {
    const card = document.getElementById(`task-${taskId}`);
    if (card) {
        card.innerHTML = buildTaskCardHTML(taskId, data);
    } else {
        createTaskCard(taskId, data);
    }

    if (data.status === 'done' && data.tracks && data.tracks.length > 0) {
        renderMusicTracks(data.tracks);
    }

    if (data.status === 'done' && data.expires_in) {
        startCountdown(taskId, data.expires_in);
    }
}

function buildTaskCardHTML(taskId, data) {
    const statusClass = data.status || 'queued';
    const statusLabels = {
        'queued': '⏳ В очереди',
        'info': '📋 Информация',
        'downloading': '⬇️ Скачивание',
        'processing': '🔄 Обработка',
        'done': '✅ Готово',
        'error': '❌ Ошибка'
    };

    let html = '';

    if (data.thumbnail) {
        html += `<img src="${escapeAttr(data.thumbnail)}" class="task-thumbnail" alt="" onerror="this.style.display='none'" loading="lazy">`;
    }

    const titleText = (data.title || 'Задача').substring(0, 80);
    html += `
        <div class="task-header">
            <span class="task-title" title="${escapeAttr(data.title || '')}">
                ${escapeHtml(titleText)}
            </span>
            <span class="task-status ${statusClass}">
                ${statusLabels[data.status] || data.status}
            </span>
        </div>
    `;

    if (data.message) {
        html += `<div class="task-message">${escapeHtml(data.message)}</div>`;
    }

    if (data.percent !== undefined && data.status !== 'error') {
        const fillClass = data.status === 'done' ? 'success' : '';
        const percent = Math.min(data.percent, 100);
        html += `
            <div class="progress-bar-wrapper">
                <div class="progress-bar-fill ${fillClass}" style="width: ${percent}%"></div>
            </div>
        `;
    }

    const details = [];
    if (data.downloaded) details.push(makeDetail('Скачано', data.downloaded));
    if (data.total && data.total !== '?') details.push(makeDetail('Всего', data.total));
    if (data.speed && data.speed !== '?') details.push(makeDetail('Скорость', data.speed));
    if (data.eta && data.eta !== '?' && data.eta !== 'Неизвестно') details.push(makeDetail('Осталось', data.eta));
    if (data.file_size) details.push(makeDetail('Размер', data.file_size));
    if (data.duration && data.duration !== 'Неизвестно') details.push(makeDetail('Длительность', data.duration));
    if (data.uploader && data.uploader !== 'Неизвестно') details.push(makeDetail('Автор', data.uploader));
    if (data.views && data.views !== 'Н/Д') details.push(makeDetail('Просмотры', data.views));
    if (data.compression) details.push(makeDetail('Сжатие', data.compression));
    if (data.original_size) details.push(makeDetail('Было', data.original_size));

    if (details.length > 0) {
        html += `<div class="task-details">${details.join('')}</div>`;
    }

    html += '<div class="task-actions">';

    if (data.status === 'done' && data.download_url) {
        const fileExtension = data.filename
            ? data.filename.split('.').pop().toUpperCase()
            : 'Файл';
        html += `<a href="${escapeAttr(data.download_url)}" class="btn btn-success btn-sm" download>📥 Скачать (${escapeHtml(fileExtension)})</a>`;
    }

    if (['queued', 'downloading', 'processing', 'info'].includes(data.status) && data.log_id) {
        html += `<button class="btn btn-cancel btn-sm" onclick="cancelTask(${data.log_id}, '${taskId}')">✕ Отмена</button>`;
    }

    html += '</div>';

    if (data.status === 'done' && data.download_url) {
        const exp = Number(data.expires_in);
        const expText = Number.isFinite(exp) && exp > 0
            ? `${Math.floor(exp / 60)}:${String(Math.floor(exp % 60)).padStart(2, '0')}`
            : 'скоро';
        html += `<div class="countdown" id="countdown-${taskId}">⏱️ Файл будет удалён через ${expText}</div>`;
    }

    return html;
}

function makeDetail(label, value) {
    return `
        <span class="task-detail">
            <span class="task-detail-label">${label}:</span>
            <span class="task-detail-value">${escapeHtml(String(value))}</span>
        </span>
    `;
}


// ========== Music Tracks Render ==========
function renderMusicTracks(tracks) {
    const container = document.getElementById('tracksContainer');
    if (!container) return;

    container.innerHTML = '';

    tracks.forEach((track) => {
        const card = document.createElement('div');
        card.className = 'track-card';

        const thumbnailHtml = track.thumbnail
            ? `<img src="${escapeAttr(track.thumbnail)}" class="track-thumb" alt="" onerror="this.style.display='none'" loading="lazy">`
            : '';

        card.innerHTML = `
            ${thumbnailHtml}
            <div class="track-info">
                <div class="track-title">${escapeHtml(track.title || 'Неизвестно')}</div>
                <div class="track-meta">
                    ${escapeHtml(track.uploader || '')} · 
                    ${escapeHtml(track.duration || '')} · 
                    ${escapeHtml(track.file_size || '')}
                </div>
            </div>
            <div class="track-actions">
                <button class="btn btn-sm" onclick="playTrack(this)"
                    data-stream="${escapeAttr(track.stream_url)}"
                    data-title="${escapeAttr(track.title)}"
                    data-artist="${escapeAttr(track.uploader || '')}"
                    data-thumb="${escapeAttr(track.thumbnail || '')}">
                    ▶️ Слушать
                </button>
                <a href="${escapeAttr(track.download_url)}" class="btn btn-success btn-sm" download>
                    📥 Скачать
                </a>
            </div>
        `;

        container.appendChild(card);
    });
}


// ========== Countdown Timer ==========
function startCountdown(taskId, totalSeconds) {
    if (countdownIntervals[taskId]) {
        clearInterval(countdownIntervals[taskId]);
    }

    let remaining = totalSeconds;

    countdownIntervals[taskId] = setInterval(() => {
        remaining--;

        const el = document.getElementById(`countdown-${taskId}`);

        if (!el || remaining <= 0) {
            clearInterval(countdownIntervals[taskId]);
            delete countdownIntervals[taskId];

            if (el) {
                el.textContent = '⚠️ Файл удалён с сервера';
                el.style.color = 'var(--error)';
            }

            const card = document.getElementById(`task-${taskId}`);
            if (card) {
                const downloadLink = card.querySelector('.btn-success');
                if (downloadLink) {
                    downloadLink.classList.remove('btn-success');
                    downloadLink.style.opacity = '0.4';
                    downloadLink.style.pointerEvents = 'none';
                    downloadLink.textContent = '❌ Файл истёк';
                    downloadLink.removeAttribute('href');
                }
            }
            return;
        }

        const minutes = Math.floor(remaining / 60);
        const seconds = remaining % 60;
        el.textContent = `⏱️ Файл будет удалён через ${minutes}:${seconds.toString().padStart(2, '0')}`;

        if (remaining <= 60) {
            el.style.color = 'var(--error)';
        } else if (remaining <= 180) {
            el.style.color = 'var(--warning)';
        }
    }, 1000);
}


// ========== Settings Page ==========
function loadSettings() {
    fetch('/api/settings/profile')
        .then(response => {
            if (!response.ok) throw new Error(`HTTP ${response.status}`);
            return response.json();
        })
        .then(data => {
            const profileEl = document.getElementById('profileInfo');
            if (profileEl) {
                const regDate = data.created_at
                    ? new Date(data.created_at).toLocaleDateString('ru-RU', {
                        day: 'numeric',
                        month: 'long',
                        year: 'numeric'
                    })
                    : 'Н/Д';

                profileEl.innerHTML = `
                    <div class="profile-item">
                        <span class="profile-label">Никнейм</span>
                        <span class="profile-value">${escapeHtml(data.username)}</span>
                    </div>
                    <div class="profile-item">
                        <span class="profile-label">Тема</span>
                        <span class="profile-value">${data.theme === 'dark' ? '🌙 Тёмная' : '☀️ Светлая'}</span>
                    </div>
                    <div class="profile-item">
                        <span class="profile-label">Дата регистрации</span>
                        <span class="profile-value">${regDate}</span>
                    </div>
                `;
            }

            const statsEl = document.getElementById('statsInfo');
            if (statsEl && data.stats) {
                statsEl.innerHTML = `
                    <div class="stats-item">
                        <span class="stats-label">Всего задач</span>
                        <span class="stats-value">${data.stats.total}</span>
                    </div>
                    <div class="stats-item">
                        <span class="stats-label">Видео скачано</span>
                        <span class="stats-value">${data.stats.videos}</span>
                    </div>
                    <div class="stats-item">
                        <span class="stats-label">Видео сжато</span>
                        <span class="stats-value">${data.stats.compressions}</span>
                    </div>
                    <div class="stats-item">
                        <span class="stats-label">Музыка</span>
                        <span class="stats-value">${data.stats.music}</span>
                    </div>
                `;
            }
        })
        .catch(err => {
            console.error('Settings load error:', err);
            const profileEl = document.getElementById('profileInfo');
            if (profileEl) {
                profileEl.innerHTML = '<p style="color: var(--error)">Ошибка загрузки</p>';
            }
        });
}


// ========== Tools: Video Info ==========
function getVideoInfo() {
    const urlInput = document.getElementById('infoUrl');
    if (!urlInput) return;

    const url = urlInput.value.trim();
    if (!url) {
        showFlash('Вставьте ссылку!', 'error');
        return;
    }

    const resultDiv = document.getElementById('videoInfoResult');
    resultDiv.style.display = 'block';
    resultDiv.innerHTML = '<div style="text-align:center; padding: 20px;"><span class="spinner"></span> Анализирую...</div>';

    fetch('/api/tools/info', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url })
    })
    .then(r => {
        if (!r.ok) return r.json().then(d => { throw new Error(d.error || 'Ошибка'); });
        return r.json();
    })
    .then(data => {
        let html = `
            <div class="video-info-card">
                <div class="video-info-header">
                    ${data.thumbnail ? `<img src="${escapeAttr(data.thumbnail)}" class="video-info-thumb" alt="">` : ''}
                    <div class="video-info-meta">
                        <h4>${escapeHtml(data.title)}</h4>
                        <p>${escapeHtml(data.uploader)} · ${escapeHtml(data.duration_str || '?')} · ${data.view_count ? data.view_count.toLocaleString() + ' просмотров' : ''}</p>
                    </div>
                </div>
                <h4 style="margin: 16px 0 8px;">📦 Доступные форматы (${data.format_count})</h4>
                <div class="formats-table-wrapper">
                    <table class="formats-table">
                        <thead>
                            <tr><th>ID</th><th>Разрешение</th><th>Формат</th><th>Видео</th><th>Аудио</th><th>Размер</th></tr>
                        </thead>
                        <tbody>
        `;
        data.formats.forEach(f => {
            html += `<tr>
                <td>${escapeHtml(f.format_id)}</td>
                <td>${escapeHtml(f.resolution)}</td>
                <td>${escapeHtml(f.ext)}</td>
                <td>${f.has_video ? '✅' : '❌'}</td>
                <td>${f.has_audio ? '✅' : '❌'}</td>
                <td>${escapeHtml(f.filesize)}</td>
            </tr>`;
        });
        html += '</tbody></table></div></div>';
        resultDiv.innerHTML = html;
    })
    .catch(err => {
        resultDiv.innerHTML = `<p style="color: var(--error); padding: 16px;">❌ ${escapeHtml(err.message)}</p>`;
    });
}


// ========== Tools: Trim ==========
function startTrim() {
    const url = (document.getElementById('trimUrl') || {}).value || '';
    const start = (document.getElementById('trimStart') || {}).value || '';
    const end = (document.getElementById('trimEnd') || {}).value || '';
    const preset = (document.getElementById('trimPreset') || {}).value || '1080p';

    if (!url.trim()) { showFlash('Вставьте ссылку!', 'error'); return; }
    if (!start.trim() || !end.trim()) { showFlash('Укажите начало и конец!', 'error'); return; }

    fetch('/api/tools/trim', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: url.trim(), start: start.trim(), end: end.trim(), preset })
    })
    .then(r => {
        if (!r.ok) return r.json().then(d => { throw new Error(d.error || 'Ошибка'); });
        return r.json();
    })
    .then(data => {
        if (data.error) { showFlash(data.error, 'error'); return; }
        createTaskCard(data.task_id, {
            status: 'queued',
            message: `✂️ Обрезка ${start} — ${end}`,
            percent: 0,
            title: url,
            log_id: data.log_id
        });
    })
    .catch(err => showFlash(err.message, 'error'));
}


// ========== Tools: Extract Audio & Convert ==========
let audioExtractFile = null;
let audioConvertFile = null;

document.addEventListener('DOMContentLoaded', () => {
    setupUploadZone('audioExtractZone', 'audioExtractInput', (f) => {
        audioExtractFile = f;
        showFileInfo('audioExtractFileInfo', f);
        const btn = document.getElementById('audioExtractBtn');
        if (btn) btn.disabled = false;
    });

    setupUploadZone('audioConvertZone', 'audioConvertInput', (f) => {
        audioConvertFile = f;
        showFileInfo('audioConvertFileInfo', f);
        const btn = document.getElementById('audioConvertBtn');
        if (btn) btn.disabled = false;
    });
});

function setupUploadZone(zoneId, inputId, onFile) {
    const zone = document.getElementById(zoneId);
    const input = document.getElementById(inputId);
    if (!zone || !input) return;

    ['dragenter', 'dragover'].forEach(e => {
        zone.addEventListener(e, ev => { ev.preventDefault(); zone.classList.add('dragover'); });
    });
    ['dragleave', 'drop'].forEach(e => {
        zone.addEventListener(e, ev => { ev.preventDefault(); zone.classList.remove('dragover'); });
    });
    zone.addEventListener('drop', e => {
        if (e.dataTransfer.files.length > 0) onFile(e.dataTransfer.files[0]);
    });
    input.addEventListener('change', e => {
        if (e.target.files.length > 0) onFile(e.target.files[0]);
    });
}

function showFileInfo(elementId, file) {
    const el = document.getElementById(elementId);
    if (!el) return;
    const sizeMB = (file.size / 1024 / 1024).toFixed(1);
    el.innerHTML = `<strong>📎 ${escapeHtml(file.name)}</strong> Размер: ${sizeMB} МБ`;
    el.style.display = 'block';
}

function startAudioExtract() {
    if (!audioExtractFile) { showFlash('Выберите видеофайл!', 'error'); return; }

    const format = (document.getElementById('audioExtractFormat') || {}).value || 'mp3';
    const quality = (document.getElementById('audioExtractQuality') || {}).value || '320';

    const btn = document.getElementById('audioExtractBtn');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Загрузка...'; }

    const fd = new FormData();
    fd.append('file', audioExtractFile);
    fd.append('format', format);
    fd.append('quality', quality);

    fetch('/api/tools/extract-audio', { method: 'POST', body: fd })
    .then(r => {
        if (!r.ok) return r.json().then(d => { throw new Error(d.error || 'Ошибка'); });
        return r.json();
    })
    .then(data => {
        createTaskCard(data.task_id, {
            status: 'queued',
            message: `🎵 Извлечение аудио (${data.original_size})...`,
            percent: 5,
            title: audioExtractFile.name,
            log_id: data.log_id
        });
        audioExtractFile = null;
        const info = document.getElementById('audioExtractFileInfo');
        const input = document.getElementById('audioExtractInput');
        if (info) info.style.display = 'none';
        if (input) input.value = '';
        if (btn) { btn.disabled = true; btn.innerHTML = '🎵 Извлечь аудио'; }
    })
    .catch(err => {
        showFlash(err.message, 'error');
        if (btn) { btn.disabled = false; btn.innerHTML = '🎵 Извлечь аудио'; }
    });
}

function startAudioConvert() {
    if (!audioConvertFile) { showFlash('Выберите аудиофайл!', 'error'); return; }

    const format = (document.getElementById('audioConvertFormat') || {}).value || 'mp3';
    const bitrate = (document.getElementById('audioConvertBitrate') || {}).value || '192';

    const btn = document.getElementById('audioConvertBtn');
    if (btn) { btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Загрузка...'; }

    const fd = new FormData();
    fd.append('file', audioConvertFile);
    fd.append('format', format);
    fd.append('bitrate', bitrate);

    fetch('/api/tools/convert-audio', { method: 'POST', body: fd })
    .then(r => {
        if (!r.ok) return r.json().then(d => { throw new Error(d.error || 'Ошибка'); });
        return r.json();
    })
    .then(data => {
        createTaskCard(data.task_id, {
            status: 'queued',
            message: `🔄 Конвертация в ${format.toUpperCase()} (${data.original_size})...`,
            percent: 5,
            title: audioConvertFile.name,
            log_id: data.log_id
        });
        audioConvertFile = null;
        const info = document.getElementById('audioConvertFileInfo');
        const input = document.getElementById('audioConvertInput');
        if (info) info.style.display = 'none';
        if (input) input.value = '';
        if (btn) { btn.disabled = true; btn.innerHTML = '🔄 Конвертировать'; }
    })
    .catch(err => {
        showFlash(err.message, 'error');
        if (btn) { btn.disabled = false; btn.innerHTML = '🔄 Конвертировать'; }
    });
}


// ========== History ==========
function loadHistory(type) {
    const container = document.getElementById('historyContainer');
    const emptyMsg = document.getElementById('historyEmpty');
    if (!container) return;

    container.innerHTML = '<div style="text-align:center; padding: 32px;"><span class="spinner"></span> Загрузка...</div>';
    if (emptyMsg) emptyMsg.style.display = 'none';

    fetch(`/api/tools/history?type=${type}`)
    .then(r => r.json())
    .then(logs => {
        if (!logs.length) {
            container.innerHTML = '';
            if (emptyMsg) emptyMsg.style.display = 'block';
            return;
        }

        const typeIcons = { 'video': '📹', 'compress': '🗜️', 'music': '🎵', 'tools': '🛠️' };
        const statusIcons = { 'done': '✅', 'error': '❌', 'expired': '⏰', 'queued': '⏳', 'downloading': '⬇️', 'processing': '🔄' };

        let html = '';
        logs.forEach(log => {
            const icon = typeIcons[log.task_type] || '📄';
            const statusIcon = statusIcons[log.status] || '❓';
            const date = log.created_at
                ? new Date(log.created_at).toLocaleString('ru-RU', {
                    day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'
                })
                : '';

            html += `
                <div class="history-item">
                    <div class="history-icon">${icon}</div>
                    <div class="history-info">
                        <div class="history-title">${escapeHtml(log.title || log.url || 'Без названия')}</div>
                        <div class="history-meta">
                            ${statusIcon} ${log.status} · ${log.file_size_str || ''} · ${date}
                        </div>
                        ${log.error ? `<div class="history-error">❌ ${escapeHtml(log.error)}</div>` : ''}
                    </div>
                </div>
            `;
        });

        container.innerHTML = html;
    })
    .catch(err => {
        container.innerHTML = `<p style="color: var(--error); padding: 16px;">Ошибка: ${escapeHtml(err.message)}</p>`;
    });
}

function filterHistory(type, btn) {
    document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    if (btn) btn.classList.add('active');
    loadHistory(type);
}


// ========== Flash Messages ==========
function showFlash(message, category) {
    category = category || 'info';

    let container = document.querySelector('.flash-container');
    if (!container) {
        container = document.createElement('div');
        container.className = 'flash-container';
        const main = document.querySelector('.main-content')
            || document.querySelector('.auth-main')
            || document.body;
        if (main.firstChild) {
            main.insertBefore(container, main.firstChild);
        } else {
            main.appendChild(container);
        }
    }

    const flash = document.createElement('div');
    flash.className = `flash flash-${category}`;
    flash.innerHTML = `
        ${escapeHtml(message)}
        <button class="flash-close" onclick="this.parentElement.remove()">×</button>
    `;
    container.appendChild(flash);

    setTimeout(() => {
        if (flash.parentElement) {
            flash.style.opacity = '0';
            flash.style.transition = 'opacity 0.3s ease';
            setTimeout(() => {
                if (flash.parentElement) flash.remove();
            }, 300);
        }
    }, 5000);
}


// ========== Utility Functions ==========
function escapeHtml(text) {
    if (text === null || text === undefined) return '';
    const div = document.createElement('div');
    div.textContent = String(text);
    return div.innerHTML;
}

function escapeAttr(text) {
    if (text === null || text === undefined) return '';
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}
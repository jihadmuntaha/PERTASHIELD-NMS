/**
 * Antigravity Pertamina Network Monitor - GIS Location-Centric Map Manager
 * Leaflet.js Real-time Integration & Interactive Device Detail Modal (map.js)
 */

(function () {
    'use strict';

    let map = null;
    let markersMap = {};         // location_id -> L.marker
    let rawLocationsMap = {};    // location_id -> location object
    let activeModalLocationId = null;
    let pingResultsMap = {};     // ip -> ping diagnostic result cache

    // Default map center: Jawa Tengah & DIY
    const DEFAULT_CENTER = [-7.25, 110.40];
    const DEFAULT_ZOOM = 8;
    const MAX_BOUNDS = [
        [-8.3, 108.5],
        [-6.2, 111.9]
    ];

    /**
     * Inisialisasi Peta Leaflet.js
     */
    function initGISMap() {
        const mapElem = document.getElementById('gis-map');
        if (!mapElem) return;

        map = L.map('gis-map', {
            center: DEFAULT_CENTER,
            zoom: DEFAULT_ZOOM,
            maxBounds: MAX_BOUNDS,
            maxBoundsViscosity: 1.0,
            zoomControl: true
        });

        // Tile Layer OpenStreetMap standar
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | PT Pertamina GIS'
        }).addTo(map);

        // Real-time Leaflet canvas recalculation on resize & orientation change
        window.addEventListener('resize', function () {
            if (map) map.invalidateSize();
        });
        window.addEventListener('orientationchange', function () {
            setTimeout(function () {
                if (map) map.invalidateSize();
            }, 250);
        });
    }

    window.refreshGISMapSize = function () {
        if (map) {
            map.invalidateSize();
        }
    };

    /**
     * Membuat L.divIcon dengan Animasi Radar Custom berdasarkan overall_status
     */
    function createRadarIcon(status, locationName) {
        let markerClass = 'marker-all-up';
        let pulseHtml = '';

        if (status === 'PARTIAL_DOWN') {
            markerClass = 'marker-partial-down';
            pulseHtml = '<div class="radar-marker-pulse"></div>';
        } else if (status === 'TOTAL_DOWN') {
            markerClass = 'marker-total-down';
            pulseHtml = '<div class="radar-marker-pulse"></div>';
        }

        const iconHtml = `
            <div class="radar-marker ${markerClass}" title="${locationName} (${status})">
                <div class="radar-marker-inner"></div>
                ${pulseHtml}
            </div>
        `;

        return L.divIcon({
            html: iconHtml,
            className: 'custom-radar-div-icon',
            iconSize: [28, 28],
            iconAnchor: [14, 14],
            popupAnchor: [0, -14]
        });
    }

    /**
     * AJAX Fetch Real-time Map Data dari /api/map-data per 5 detik
     */
    function fetchMapData() {
        $.ajax({
            url: '/api/map-data',
            method: 'GET',
            dataType: 'json',
            success: function (res) {
                if (res.status === 'success' && Array.isArray(res.locations)) {
                    renderLocationsOnMap(res.locations);

                    const isPrometheusOff = (res.prometheus_online === false);
                    const hasDownLocs = res.locations.some(loc => loc.overall_status !== 'ALL_UP' || (loc.down_count && loc.down_count > 0));
                    if (typeof window.updateTabTitleStatus === 'function') {
                        window.updateTabTitleStatus(isPrometheusOff || hasDownLocs);
                    }
                }
            },
            error: function (xhr, status, error) {
                console.warn('Map data fetch warning:', error);
            }
        });
    }

    /**
     * Render & Smooth Update Marker Lokasi pada Peta Leaflet.js
     */
    function renderLocationsOnMap(locations) {
        const selectedFilter = $('#map-filter-status').val() || 'ALL';

        let countAllUp = 0;
        let countPartial = 0;
        let countTotalDown = 0;
        let totalLoc = locations.length;

        // Simpan data mentah terbaru
        locations.forEach(loc => {
            rawLocationsMap[loc.location_id] = loc;

            if (loc.overall_status === 'ALL_UP') countAllUp++;
            else if (loc.overall_status === 'PARTIAL_DOWN') countPartial++;
            else if (loc.overall_status === 'TOTAL_DOWN') countTotalDown++;
        });

        // Update Summary Cards Header
        $('#map-stat-all-up').text(countAllUp);
        $('#map-stat-partial').text(countPartial);
        $('#map-stat-total-down').text(countTotalDown);
        $('#map-stat-total-loc').text(totalLoc);

        // Process markers
        locations.forEach(loc => {
            const locId = loc.location_id;
            const lat = parseFloat(loc.lat) || DEFAULT_CENTER[0];
            const lng = parseFloat(loc.lng) || DEFAULT_CENTER[1];
            const status = loc.overall_status;

            const matchesFilter = (selectedFilter === 'ALL') || (status === selectedFilter);

            const icon = createRadarIcon(status, loc.location_name);

            // Dynamic Multi-IP Summary Popup HTML
            let summaryLabel = 'ALL HEALTHY';
            let summaryBadgeClass = 'badge-all-up';
            if (status === 'PARTIAL_DOWN') {
                summaryLabel = 'PARTIAL WARNING';
                summaryBadgeClass = 'badge-partial-down';
            } else if (status === 'TOTAL_DOWN') {
                summaryLabel = 'ALL DOWN';
                summaryBadgeClass = 'badge-total-down';
            }

            let deviceListHtml = '';
            if (Array.isArray(loc.devices)) {
                deviceListHtml = loc.devices.slice(0, 4).map(d => {
                    const isUp = (d.status === 'UP');
                    const dotIcon = isUp ? '🟢' : '🔴';
                    const statusText = isUp ? 'UP' : 'DOWN';
                    const statusColorClass = isUp ? 'text-success' : 'text-danger';
                    return `
                        <div class="d-flex align-items-center justify-content-between py-1 border-bottom border-secondary border-opacity-10" style="font-size: 0.75rem;">
                            <div class="text-truncate me-2" style="max-width: 170px;" title="${d.type} (${d.ip})">
                                <span class="me-1">${dotIcon}</span>
                                <span class="fw-semibold card-title-text">${d.type}</span>
                                <span class="text-muted small">(${d.ip})</span>
                            </div>
                            <span class="fw-bold code-font ${statusColorClass}">${statusText}</span>
                        </div>
                    `;
                }).join('');

                if (loc.devices.length > 4) {
                    deviceListHtml += `
                        <div class="text-center py-1 text-muted small" style="font-size: 0.7rem;">
                            + ${loc.devices.length - 4} target perangkat lainnya...
                        </div>
                    `;
                }
            }

            const popupHtml = `
                <div class="p-2 code-font" style="min-width: 230px; max-width: 280px;">
                    <div class="fw-bold fs-6 mb-1 card-title-text text-truncate" title="${loc.location_name}">${loc.location_name}</div>
                    <div class="d-flex align-items-center justify-content-between mb-2">
                        <span class="badge-overall ${summaryBadgeClass} py-1 px-2" style="font-size: 0.7rem;">
                            ${loc.up_count}/${loc.total_devices} Online
                        </span>
                        <small class="text-muted fw-semibold" style="font-size: 0.7rem;">${summaryLabel}</small>
                    </div>
                    <div class="mb-2 bg-body-tertiary p-2 rounded-2 border border-secondary border-opacity-10">
                        ${deviceListHtml}
                    </div>
                    <button class="btn btn-sm btn-primary w-100 btn-open-detail rounded-pill py-1 fw-semibold" data-loc-id="${locId}">
                        <i class="fa-solid fa-list-check me-1"></i> View Full Detail
                    </button>
                </div>
            `;

            if (markersMap[locId]) {
                // Smooth Update marker yang sudah ada tanpa me-render ulang seluruh layer
                const marker = markersMap[locId];
                marker.setIcon(icon);
                marker.setLatLng([lat, lng]);
                marker.getPopup().setContent(popupHtml);

                if (matchesFilter) {
                    if (!map.hasLayer(marker)) map.addLayer(marker);
                } else {
                    if (map.hasLayer(marker)) map.removeLayer(marker);
                }
            } else {
                // Buat Marker Baru
                const marker = L.marker([lat, lng], { icon: icon });
                marker.bindPopup(popupHtml, { maxWidth: 300 });

                marker.on('click', function () {
                    openLocationDetailModal(locId);
                });

                markersMap[locId] = marker;

                if (matchesFilter) {
                    marker.addTo(map);
                }
            }
        });

        // Update modal live jika sedang terbuka untuk lokasi tertentu
        if (activeModalLocationId && rawLocationsMap[activeModalLocationId]) {
            updateModalContent(rawLocationsMap[activeModalLocationId]);
        }
    }

    /**
     * Membuka & Menampilkan Modal Detail Perangkat (#deviceDetailModal)
     */
    function openLocationDetailModal(locId) {
        const loc = rawLocationsMap[locId];
        if (!loc) return;

        activeModalLocationId = locId;
        updateModalContent(loc);

        const modalElem = document.getElementById('deviceDetailModal');
        if (modalElem) {
            const bsModal = bootstrap.Modal.getOrCreateInstance(modalElem);
            bsModal.show();
        }
    }

    /**
     * Memperbarui Konten Modal Detail Perangkat secara Dinamis
     */
    function updateModalContent(loc) {
        $('#modalLocationName').text(loc.location_name);
        $('#modalLocationId').text(`ID: ${loc.location_id}`);
        $('#modalCoords').text(`${parseFloat(loc.lat).toFixed(4)}, ${parseFloat(loc.lng).toFixed(4)}`);
        $('#modalUpCount').text(loc.up_count);
        $('#modalDownCount').text(loc.down_count);
        $('#modalTotalDevices').text(loc.total_devices);

        // Overall Status Badge Update
        const badgeElem = $('#modalOverallBadge');
        badgeElem.removeClass('badge-all-up badge-partial-down badge-total-down');

        let badgeIcon = 'fa-circle-check';
        let badgeClass = 'badge-all-up';

        if (loc.overall_status === 'PARTIAL_DOWN') {
            badgeIcon = 'fa-triangle-exclamation';
            badgeClass = 'badge-partial-down';
        } else if (loc.overall_status === 'TOTAL_DOWN') {
            badgeIcon = 'fa-radiation';
            badgeClass = 'badge-total-down';
        }

        badgeElem.addClass(badgeClass).html(`<i class="fa-solid ${badgeIcon} me-1"></i> ${loc.overall_status}`);

        // Table Devices Body Update
        const tbody = $('#modalDeviceTableBody');
        tbody.empty();

        if (!Array.isArray(loc.devices) || loc.devices.length === 0) {
            tbody.html(`
                <tr>
                    <td colspan="5" class="text-center py-4 text-muted">
                        Tidak ada perangkat terdaftar pada lokasi ini.
                    </td>
                </tr>
            `);
            return;
        }

        const nowTimeStr = new Date().toLocaleTimeString('id-ID', { hour12: false });

        loc.devices.forEach(dev => {
            const devType = dev.type || 'Router';
            let devTypeHtml = '';

            const lowerType = devType.toLowerCase();
            if (lowerType.includes('router')) {
                devTypeHtml = `<i class="fa-solid fa-network-wired text-primary me-2 fs-6"></i> <span class="fw-bold">Router</span>`;
            } else if (lowerType.includes('wifi') || lowerType.includes('ap')) {
                devTypeHtml = `<i class="fa-solid fa-wifi text-info me-2 fs-6"></i> <span class="fw-bold">WiFi AP</span>`;
            } else if (lowerType.includes('cctv') || lowerType.includes('camera')) {
                devTypeHtml = `<i class="fa-solid fa-video text-warning me-2 fs-6"></i> <span class="fw-bold">CCTV Camera</span>`;
            } else if (lowerType.includes('server')) {
                devTypeHtml = `<i class="fa-solid fa-server text-secondary me-2 fs-6"></i> <span class="fw-bold">Server</span>`;
            } else {
                devTypeHtml = `<i class="fa-solid fa-box text-primary me-2 fs-6"></i> <span class="fw-bold">${devType}</span>`;
            }

            const isUp = (dev.status === 'UP');
            const statusBadge = isUp
                ? `<span class="badge-device-status badge-device-up"><i class="fa-solid fa-circle-check"></i> UP</span>`
                : `<span class="badge-device-status badge-device-down"><i class="fa-solid fa-circle-xmark"></i> DOWN</span>`;

            const devIp = dev.ip;
            const pingRes = pingResultsMap[devIp];
            let diagHtml = '';

            if (pingRes) {
                if (pingRes.status === 'loading') {
                    diagHtml = `
                        <button class="btn btn-xs btn-outline-info rounded-pill px-2 py-1 fw-semibold code-font" disabled style="font-size: 0.725rem;">
                            <i class="fa-solid fa-spinner fa-spin me-1"></i> Testing...
                        </button>
                    `;
                } else if (pingRes.status === 'Reachable') {
                    diagHtml = `
                        <div class="d-inline-flex align-items-center gap-1">
                            <span class="diag-badge-reachable" title="${pingRes.message || 'Connection Stable'}">
                                🟢 ${pingRes.avg_latency_ms} | ${pingRes.packet_loss} Loss
                            </span>
                            <button class="btn btn-link btn-xs p-0 text-muted btn-test-ping ms-1" data-ip="${devIp}" title="Test Ulang">
                                <i class="fa-solid fa-rotate-right" style="font-size: 0.7rem;"></i>
                            </button>
                        </div>
                    `;
                } else {
                    diagHtml = `
                        <div class="d-inline-flex align-items-center gap-1">
                            <span class="diag-badge-unreachable" title="${pingRes.message || 'Timeout / Unreachable'}">
                                🔴 Timeout / Unreachable
                            </span>
                            <button class="btn btn-link btn-xs p-0 text-muted btn-test-ping ms-1" data-ip="${devIp}" title="Test Ulang">
                                <i class="fa-solid fa-rotate-right" style="font-size: 0.7rem;"></i>
                            </button>
                        </div>
                    `;
                }
            } else {
                diagHtml = `
                    <button class="btn btn-xs btn-test-ping" data-ip="${devIp}">
                        ⚡ Test Ping
                    </button>
                `;
            }

            tbody.append(`
                <tr>
                    <td class="code-font card-title-text">${devTypeHtml}</td>
                    <td class="code-font text-primary fw-bold">
                        <i class="fa-solid fa-link me-1 text-muted small"></i>${dev.ip}
                    </td>
                    <td class="text-center">${statusBadge}</td>
                    <td class="code-font small card-sub-text fw-semibold">${nowTimeStr}</td>
                    <td class="text-center diag-cell" data-ip="${devIp}">${diagHtml}</td>
                </tr>
            `);
        });
    }

    // Listener saat modal ditutup
    $(document).on('hidden.bs.modal', '#deviceDetailModal', function () {
        activeModalLocationId = null;
    });

    // Delegasi handler untuk tombol "⚡ Test Ping"
    $(document).on('click', '.btn-test-ping', function (e) {
        e.preventDefault();
        const btn = $(this);
        const ip = btn.data('ip');
        if (!ip) return;

        pingResultsMap[ip] = { status: 'loading' };

        const targetCell = $(`td.diag-cell[data-ip="${ip}"]`);
        if (targetCell.length) {
            targetCell.html(`
                <button class="btn btn-xs btn-outline-info rounded-pill px-2 py-1 fw-semibold code-font" disabled style="font-size: 0.725rem;">
                    <i class="fa-solid fa-spinner fa-spin me-1"></i> Testing...
                </button>
            `);
        }

        $.ajax({
            url: `/api/diagnose/${encodeURIComponent(ip)}`,
            method: 'GET',
            dataType: 'json',
            success: function (res) {
                pingResultsMap[ip] = res;

                const cell = $(`td.diag-cell[data-ip="${ip}"]`);
                if (!cell.length) return;

                if (res && res.status === 'Reachable') {
                    cell.html(`
                        <div class="d-inline-flex align-items-center gap-1">
                            <span class="diag-badge-reachable" title="${res.message || 'Connection Stable'}">
                                🟢 ${res.avg_latency_ms} | ${res.packet_loss} Loss
                            </span>
                            <button class="btn btn-link btn-xs p-0 text-muted btn-test-ping ms-1" data-ip="${ip}" title="Test Ulang">
                                <i class="fa-solid fa-rotate-right" style="font-size: 0.7rem;"></i>
                            </button>
                        </div>
                    `);
                } else {
                    const msg = (res && res.message) ? res.message : 'Timeout / Unreachable';
                    cell.html(`
                        <div class="d-inline-flex align-items-center gap-1">
                            <span class="diag-badge-unreachable" title="${msg}">
                                🔴 Timeout / Unreachable
                            </span>
                            <button class="btn btn-link btn-xs p-0 text-muted btn-test-ping ms-1" data-ip="${ip}" title="Test Ulang">
                                <i class="fa-solid fa-rotate-right" style="font-size: 0.7rem;"></i>
                            </button>
                        </div>
                    `);
                }
            },
            error: function (xhr, status, err) {
                pingResultsMap[ip] = {
                    status: 'Unreachable',
                    avg_latency_ms: 'N/A',
                    packet_loss: '100%',
                    message: 'Diagnostic Failed (Request Error)'
                };

                const cell = $(`td.diag-cell[data-ip="${ip}"]`);
                if (cell.length) {
                    cell.html(`
                        <div class="d-inline-flex align-items-center gap-1">
                            <span class="diag-badge-unreachable" title="Diagnostic Failed">
                                🔴 Timeout / Unreachable
                            </span>
                            <button class="btn btn-link btn-xs p-0 text-muted btn-test-ping ms-1" data-ip="${ip}" title="Test Ulang">
                                <i class="fa-solid fa-rotate-right" style="font-size: 0.7rem;"></i>
                            </button>
                        </div>
                    `);
                }
            }
        });
    });

    // Delegasi handler untuk tombol "Detail Perangkat" pada Popup
    $(document).on('click', '.btn-open-detail', function () {
        const locId = $(this).data('loc-id');
        if (locId) {
            openLocationDetailModal(locId);
        }
    });

    // Event Filter Status Listener
    $('#map-filter-status').on('change', function () {
        fetchMapData();
    });

    // Refresh Buttons Handler
    $('#btn-refresh-map, #btnModalRefresh').on('click', function () {
        const btn = $(this);
        btn.prop('disabled', true);
        fetchMapData();
        setTimeout(() => btn.prop('disabled', false), 1000);
    });

    // Simulation Partial Down & Reset Handlers
    $(document).on('click', '#btn-simulate-partial', function () {
        const btn = $(this);
        btn.prop('disabled', true);
        $.ajax({
            url: '/api/simulate-partial',
            method: 'GET',
            dataType: 'json',
            success: function (res) {
                fetchMapData();
                if (typeof fetchOverviewStatus === 'function') fetchOverviewStatus();
                setTimeout(() => btn.prop('disabled', false), 600);
            },
            error: function () {
                btn.prop('disabled', false);
            }
        });
    });

    $(document).on('click', '#btn-reset-simulation', function () {
        const btn = $(this);
        btn.prop('disabled', true);
        $.ajax({
            url: '/api/simulate-partial?action=reset',
            method: 'GET',
            dataType: 'json',
            success: function (res) {
                fetchMapData();
                if (typeof fetchOverviewStatus === 'function') fetchOverviewStatus();
                setTimeout(() => btn.prop('disabled', false), 600);
            },
            error: function () {
                btn.prop('disabled', false);
            }
        });
    });

    // Document Ready Initialization
    $(document).ready(function () {
        initGISMap();
        fetchMapData();

        // Auto-polling data lokasi setiap 5 detik
        setInterval(fetchMapData, 5000);
    });
})();

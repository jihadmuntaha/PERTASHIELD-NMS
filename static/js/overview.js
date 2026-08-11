/**
 * Overview Analytics & Real-Time Network Trend Chart Manager
 * Antigravity Pertamina Network Monitor
 */

(function () {
    'use strict';

    let trendChart = null;
    let upTrendChart = null;
    let downTrendChart = null;
    let doughnutChart = null;
    const MAX_DATA_POINTS = 25;

    /**
     * Inisialisasi Chart.js untuk Doughnut (Rasio) & Line Charts Terpisah (UP & DOWN)
     */
    window.initOverviewCharts = function () {
        const isDark = document.body.classList.contains('dark-theme');
        const tickColor = isDark ? '#94a3b8' : '#475569';
        const gridColor = isDark ? 'rgba(51, 65, 85, 0.4)' : 'rgba(226, 232, 240, 0.8)';

        // 1. Doughnut Chart (Ratio UP vs DOWN)
        const doughnutElem = document.getElementById('doughnutChart');
        if (doughnutElem) {
            const ctxD = doughnutElem.getContext('2d');
            if (doughnutChart) doughnutChart.destroy();
            doughnutChart = new Chart(ctxD, {
                type: 'doughnut',
                data: {
                    labels: ['Devices Online (UP)', 'Devices Offline (DOWN)'],
                    datasets: [{
                        data: [0, 0],
                        backgroundColor: ['#10b981', '#ed1c24'],
                        borderWidth: 2,
                        borderColor: isDark ? '#0f172a' : '#ffffff'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    cutout: '70%',
                    plugins: {
                        legend: {
                            position: 'bottom',
                            labels: {
                                color: tickColor,
                                font: { family: 'Inter', size: 12, weight: '600' },
                                padding: 12
                            }
                        },
                        tooltip: {
                            callbacks: {
                                label: function (context) {
                                    const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                    const val = context.raw || 0;
                                    const pct = total > 0 ? ((val / total) * 100).toFixed(1) : 0;
                                    return ` ${context.label}: ${val} (${pct}%)`;
                                }
                            }
                        }
                    }
                }
            });
        }

        // 2. Terpisah: Line Chart Tren Perangkat UP (Online)
        const upElem = document.getElementById('upTrendChart');
        if (upElem) {
            const ctxUp = upElem.getContext('2d');
            if (upTrendChart) upTrendChart.destroy();
            upTrendChart = new Chart(ctxUp, {
                type: 'line',
                data: {
                    labels: [],
                    datasets: [{
                        label: 'Perangkat UP (Online)',
                        data: [],
                        borderColor: '#10b981',
                        backgroundColor: 'rgba(16, 185, 129, 0.15)',
                        fill: true,
                        tension: 0.35,
                        borderWidth: 2.5,
                        pointRadius: 3,
                        pointHoverRadius: 6,
                        pointBackgroundColor: '#10b981'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    scales: {
                        x: {
                            grid: { color: gridColor },
                            ticks: { color: tickColor, font: { family: 'JetBrains Mono', size: 10 } }
                        },
                        y: {
                            beginAtZero: true,
                            grid: { color: gridColor },
                            ticks: { precision: 0, color: tickColor, font: { family: 'Inter', size: 11 } }
                        }
                    },
                    plugins: {
                        legend: {
                            position: 'top',
                            align: 'end',
                            labels: { color: tickColor, font: { family: 'Inter', size: 12, weight: '600' } }
                        }
                    }
                }
            });
        }

        // 3. Terpisah: Line Chart Tren Perangkat DOWN (Offline / Lonjakan Insiden)
        const downElem = document.getElementById('downTrendChart');
        if (downElem) {
            const ctxDown = downElem.getContext('2d');
            if (downTrendChart) downTrendChart.destroy();
            downTrendChart = new Chart(ctxDown, {
                type: 'line',
                data: {
                    labels: [],
                    datasets: [{
                        label: 'Perangkat DOWN (Offline / Insiden)',
                        data: [],
                        borderColor: '#ed1c24',
                        backgroundColor: 'rgba(237, 28, 36, 0.15)',
                        fill: true,
                        tension: 0.35,
                        borderWidth: 2.5,
                        pointRadius: 3,
                        pointHoverRadius: 6,
                        pointBackgroundColor: '#ed1c24'
                    }]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    scales: {
                        x: {
                            grid: { color: gridColor },
                            ticks: { color: tickColor, font: { family: 'JetBrains Mono', size: 10 } }
                        },
                        y: {
                            beginAtZero: true,
                            grid: { color: gridColor },
                            ticks: { precision: 0, color: tickColor, font: { family: 'Inter', size: 11 } }
                        }
                    },
                    plugins: {
                        legend: {
                            position: 'top',
                            align: 'end',
                            labels: { color: tickColor, font: { family: 'Inter', size: 12, weight: '600' } }
                        }
                    }
                }
            });
        }

        // 4. Combined Line Chart (Fallback / Combined View)
        const trendElem = document.getElementById('networkTrendChart');
        if (trendElem && !upElem && !downElem) {
            const ctxL = trendElem.getContext('2d');
            if (trendChart) trendChart.destroy();
            trendChart = new Chart(ctxL, {
                type: 'line',
                data: {
                    labels: [],
                    datasets: [
                        {
                            label: 'Perangkat UP (Online)',
                            data: [],
                            borderColor: '#10b981',
                            backgroundColor: 'rgba(16, 185, 129, 0.12)',
                            fill: true,
                            tension: 0.35,
                            borderWidth: 2.5,
                            pointRadius: 3,
                            pointHoverRadius: 6,
                            pointBackgroundColor: '#10b981'
                        },
                        {
                            label: 'Perangkat DOWN (Offline)',
                            data: [],
                            borderColor: '#ed1c24',
                            backgroundColor: 'rgba(237, 28, 36, 0.12)',
                            fill: true,
                            tension: 0.35,
                            borderWidth: 2.5,
                            pointRadius: 3,
                            pointHoverRadius: 6,
                            pointBackgroundColor: '#ed1c24'
                        }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    scales: {
                        x: {
                            grid: { color: gridColor },
                            ticks: { color: tickColor, font: { family: 'JetBrains Mono', size: 11 } }
                        },
                        y: {
                            beginAtZero: true,
                            grid: { color: gridColor },
                            ticks: { precision: 0, color: tickColor, font: { family: 'Inter', size: 11 } }
                        }
                    },
                    plugins: {
                        legend: {
                            position: 'top',
                            align: 'end',
                            labels: { color: tickColor, font: { family: 'Inter', size: 12, weight: '600' } }
                        }
                    }
                }
            });
        }
    };

    /**
     * Kalkulasi Snapshot Real-Time & Update Data Chart Synchronous per Interval Timestamp
     * @param {Array} devices - Array of device objects from /api/status endpoint
     * @param {string} timestampStr - Optional custom timestamp HH:MM:SS
     */
    window.updateNetworkTrendData = function (devices, timestampStr, summaryObj) {
        if (!Array.isArray(devices) && !summaryObj) return;

        // Auto-initialize charts if canvas elements exist and charts are not yet initialized
        if (!trendChart && !upTrendChart && !downTrendChart && !doughnutChart) {
            window.initOverviewCharts();
        }

        // 1. Snapshot Real-Time Calculation using Complementary Formula (count_down = total - count_up)
        let count_up = 0;
        let count_down = 0;

        if (summaryObj && typeof summaryObj.online === 'number' && typeof summaryObj.offline === 'number') {
            count_up = summaryObj.online;
            count_down = summaryObj.offline;
        } else if (Array.isArray(devices)) {
            const total = devices.length;
            devices.forEach(dev => {
                if (dev.status === 'UP' || dev.is_online === true) {
                    count_up++;
                }
            });
            count_down = Math.max(0, total - count_up);
        }

        const timeLabel = timestampStr || new Date().toLocaleTimeString('id-ID', { hour12: false });

        // 2. Update Doughnut Chart (Ratio)
        if (doughnutChart) {
            doughnutChart.data.datasets[0].data = [count_up, count_down];
            doughnutChart.update('none');
        }

        // 3. Update Terpisah: Line Chart Perangkat UP
        if (upTrendChart) {
            upTrendChart.data.labels.push(timeLabel);
            upTrendChart.data.datasets[0].data.push(count_up);
            if (upTrendChart.data.labels.length > MAX_DATA_POINTS) {
                upTrendChart.data.labels.shift();
                upTrendChart.data.datasets[0].data.shift();
            }
            upTrendChart.update();
        }

        // 4. Update Terpisah: Line Chart Perangkat DOWN (Spike saat insiden)
        if (downTrendChart) {
            downTrendChart.data.labels.push(timeLabel);
            downTrendChart.data.datasets[0].data.push(count_down);
            if (downTrendChart.data.labels.length > MAX_DATA_POINTS) {
                downTrendChart.data.labels.shift();
                downTrendChart.data.datasets[0].data.shift();
            }
            downTrendChart.update();
        }

        // 5. Update Combined Line Chart (Jika menggunakan 1 canvas)
        if (trendChart) {
            trendChart.data.labels.push(timeLabel);
            trendChart.data.datasets[0].data.push(count_up);
            trendChart.data.datasets[1].data.push(count_down);

            if (trendChart.data.labels.length > MAX_DATA_POINTS) {
                trendChart.data.labels.shift();
                trendChart.data.datasets[0].data.shift();
                trendChart.data.datasets[1].data.shift();
            }

            trendChart.update();
        }
    };

    /**
     * Populate Chart History from /api/history endpoint
     * @param {Array} historyArray - Array of history objects {time, online, offline, total}
     */
    window.populateChartHistory = function (historyArray) {
        if (!Array.isArray(historyArray) || historyArray.length === 0) return;

        if (!trendChart && !upTrendChart && !downTrendChart) {
            window.initOverviewCharts();
        }

        const labels = historyArray.map(item => item.time);
        const upData = historyArray.map(item => item.online);
        const downData = historyArray.map(item => item.offline);

        if (upTrendChart) {
            upTrendChart.data.labels = labels;
            upTrendChart.data.datasets[0].data = upData;
            upTrendChart.update();
        }

        if (downTrendChart) {
            downTrendChart.data.labels = labels;
            downTrendChart.data.datasets[0].data = downData;
            downTrendChart.update();
        }

        if (trendChart) {
            trendChart.data.labels = labels;
            trendChart.data.datasets[0].data = upData;
            trendChart.data.datasets[1].data = downData;
            trendChart.update();
        }
    };

    /**
     * Sesuaikan warna tema Chart saat beralih antara Dark / Light mode
     */
    window.updateOverviewChartsTheme = function () {
        const isDark = document.body.classList.contains('dark-theme');
        const tickColor = isDark ? '#94a3b8' : '#475569';
        const gridColor = isDark ? 'rgba(51, 65, 85, 0.4)' : 'rgba(226, 232, 240, 0.8)';

        [trendChart, upTrendChart, downTrendChart].forEach(chart => {
            if (chart) {
                chart.options.scales.x.ticks.color = tickColor;
                chart.options.scales.y.ticks.color = tickColor;
                chart.options.scales.x.grid.color = gridColor;
                chart.options.scales.y.grid.color = gridColor;
                chart.options.plugins.legend.labels.color = tickColor;
                chart.update();
            }
        });

        if (doughnutChart) {
            doughnutChart.data.datasets[0].borderColor = isDark ? '#0f172a' : '#ffffff';
            doughnutChart.options.plugins.legend.labels.color = tickColor;
            doughnutChart.update();
        }
    };
})();

/* ============================================================
   RA Outreach Pipeline — frontend
   Vanilla JS. Polls /api/status, runs/stops stages, updates UI.
   ============================================================ */
(function () {
    'use strict';

    var STAGES = ['discover', 'score', 'affinity', 'enrich', 'draft', 'send'];
    var ALL_STAGES = ['discover', 'score', 'affinity', 'enrich', 'draft', 'review', 'send'];
    var POLL_IDLE_MS = 5000;
    var POLL_RUNNING_MS = 1000;
    var MAX_LOG_MESSAGES = 10;

    /* ------------------------------------------------------------
       API
       ------------------------------------------------------------ */
    var API = {
        getStatus: function () {
            return fetch('/api/status', {
                method: 'GET',
                headers: { 'Accept': 'application/json' },
                credentials: 'same-origin'
            }).then(function (res) {
                if (!res.ok) throw new Error('status ' + res.status);
                return res.json();
            });
        },
        getUsage: function () {
            return fetch('/api/usage', {
                method: 'GET',
                headers: { 'Accept': 'application/json' },
                credentials: 'same-origin'
            }).then(function (res) {
                if (!res.ok) throw new Error('usage ' + res.status);
                return res.json();
            });
        },
        runStage: function (name) {
            return fetch('/api/run/' + encodeURIComponent(name), {
                method: 'POST',
                headers: { 'Accept': 'application/json' },
                credentials: 'same-origin'
            }).then(function (res) {
                return res.json().catch(function () { return {}; }).then(function (body) {
                    return { status: res.status, body: body };
                });
            });
        },
        stop: function () {
            return fetch('/api/stop', {
                method: 'POST',
                headers: { 'Accept': 'application/json' },
                credentials: 'same-origin'
            }).then(function (res) {
                return res.json().catch(function () { return {}; }).then(function (body) {
                    return { status: res.status, body: body };
                });
            });
        }
    };

    /* ------------------------------------------------------------
       UI
       ------------------------------------------------------------ */
    var lastMessageKeys = {};

    function el(selector, root) {
        return (root || document).querySelector(selector);
    }
    function els(selector, root) {
        return Array.prototype.slice.call((root || document).querySelectorAll(selector));
    }

    function setText(node, value) {
        if (node && node.textContent !== String(value)) node.textContent = String(value);
    }

    function formatTime(iso) {
        if (!iso) return '';
        try {
            var d = new Date(iso);
            if (isNaN(d.getTime())) return '';
            var hh = String(d.getHours()).padStart(2, '0');
            var mm = String(d.getMinutes()).padStart(2, '0');
            var ss = String(d.getSeconds()).padStart(2, '0');
            return hh + ':' + mm + ':' + ss;
        } catch (e) {
            return '';
        }
    }

    function messageKey(msg) {
        return (msg.timestamp || '') + '|' + (msg.text || '');
    }

    var UI = {
        updateStats: function (summary) {
            if (!summary) return;
            els('[data-stat]').forEach(function (node) {
                var key = node.getAttribute('data-stat');
                if (Object.prototype.hasOwnProperty.call(summary, key)) {
                    setText(node, summary[key]);
                }
            });
            els('[data-pending-count]').forEach(function (node) {
                var stage = node.getAttribute('data-pending-count');
                var key = stage + '_pending';
                if (Object.prototype.hasOwnProperty.call(summary, key)) {
                    setText(node, summary[key]);
                }
            });
            // Special handling for the score stage's pending text:
            // when score_pending is 0, show "All scored ✓" instead of "0 professors awaiting scoring".
            if (Object.prototype.hasOwnProperty.call(summary, 'score_pending')) {
                var scorePending = Number(summary.score_pending) || 0;
                var scorePendingNode = document.querySelector('[data-stage-pending="score"]');
                if (scorePendingNode) {
                    if (scorePending === 0) {
                        scorePendingNode.textContent = 'All scored ✓';
                    } else {
                        scorePendingNode.innerHTML = '';
                        var countSpan = document.createElement('span');
                        countSpan.setAttribute('data-pending-count', 'score');
                        countSpan.textContent = String(scorePending);
                        scorePendingNode.appendChild(countSpan);
                        scorePendingNode.appendChild(
                            document.createTextNode(' professors awaiting scoring')
                        );
                    }
                }
            }
            // Same for affinity stage.
            if (Object.prototype.hasOwnProperty.call(summary, 'affinity_pending')) {
                var affPending = Number(summary.affinity_pending) || 0;
                var scorePendingTotal = Number(summary.score_pending) || 0;
                var affNode = document.querySelector('[data-stage-pending="affinity"]');
                if (affNode) {
                    if (affPending === 0 && scorePendingTotal === 0) {
                        affNode.textContent = 'All checked ✓';
                    } else if (affPending === 0 && scorePendingTotal > 0) {
                        affNode.textContent = 'Run Stage 1.5 first';
                    } else {
                        affNode.innerHTML = '';
                        var s = document.createElement('span');
                        s.setAttribute('data-pending-count', 'affinity');
                        s.textContent = String(affPending);
                        affNode.appendChild(s);
                        affNode.appendChild(
                            document.createTextNode(' scored profs awaiting affinity check')
                        );
                    }
                }
            }
        },

        updateUsageWidget: function (usage) {
            var card = document.querySelector('[data-widget="gemini-usage"]');
            if (!card) return;

            var safe = usage || {};
            var dailyLimit = (typeof safe.daily_limit === 'number' && safe.daily_limit > 0) ? safe.daily_limit : 1500;
            var usedToday = (typeof safe.used_today === 'number') ? safe.used_today : 0;
            var bySource = safe.by_source || {};
            var scoreCalls = (typeof bySource.score === 'number') ? bySource.score : 0;
            var draftCalls = (typeof bySource.draft === 'number') ? bySource.draft : 0;
            var pct = (usedToday / dailyLimit) * 100;
            if (pct < 0) pct = 0;
            var fillPct = pct > 100 ? 100 : pct;

            var usedNode = card.querySelector('[data-usage-used]');
            var limitNode = card.querySelector('[data-usage-limit]');
            var fillNode = card.querySelector('[data-usage-fill]');
            var scoreNode = card.querySelector('[data-usage-score]');
            var draftNode = card.querySelector('[data-usage-draft]');
            var bar = fillNode && fillNode.parentElement;

            if (usedNode) setText(usedNode, usedToday);
            if (limitNode) setText(limitNode, dailyLimit);
            if (scoreNode) setText(scoreNode, scoreCalls);
            if (draftNode) setText(draftNode, draftCalls);

            if (fillNode) {
                fillNode.style.width = fillPct.toFixed(1) + '%';
                fillNode.classList.remove('bar-ok', 'bar-warn', 'bar-danger');
                if (pct > 90) {
                    fillNode.classList.add('bar-danger');
                } else if (pct >= 70) {
                    fillNode.classList.add('bar-warn');
                } else {
                    fillNode.classList.add('bar-ok');
                }
            }

            if (bar) {
                bar.setAttribute('aria-valuemax', String(dailyLimit));
                bar.setAttribute('aria-valuenow', String(usedToday));
            }
        },

        updateStageDisabledStates: function (status) {
            var summary = status.stats_summary || {};
            var running = !!status.running;
            var runningStage = status.stage;

            STAGES.forEach(function (stage) {
                var btn = document.querySelector('button[data-stage="' + stage + '"][data-action="run"]');
                if (!btn) return;

                var pendingKey = stage + '_pending';
                var pending = summary[pendingKey];
                var hasPending = pending === undefined || pending === -1 || pending > 0;

                var sentToday = summary.sent_today || 0;
                var sendCapHit = (stage === 'send' && sentToday >= 15);

                var disabledByOtherRunning = running && runningStage !== stage;
                var disabledByNoWork = !hasPending;

                btn.disabled = disabledByOtherRunning || disabledByNoWork || sendCapHit;
            });
        },

        updateStageBadges: function (status) {
            var running = !!status.running;
            var runningStage = status.stage;

            ALL_STAGES.forEach(function (stage) {
                var card = document.querySelector('[data-stage-card="' + stage + '"]');
                var badge = document.querySelector('[data-stage-badge="' + stage + '"]');
                if (!card || !badge) return;

                card.classList.remove('is-running', 'is-complete');
                badge.classList.remove('is-running', 'is-complete');

                if (running && runningStage === stage) {
                    card.classList.add('is-running');
                    badge.classList.add('is-running');
                }
            });
        },

        showOnlyRunningProgress: function (status) {
            var running = !!status.running;
            var runningStage = status.stage;

            STAGES.forEach(function (stage) {
                var box = document.querySelector('[data-stage-progress="' + stage + '"]');
                if (!box) return;

                if (running && runningStage === stage) {
                    // Active: show, mark as running
                    box.hidden = false;
                    box.dataset.state = 'running';
                    var stopBtn = box.querySelector('button[data-action="stop"], button[data-action="dismiss"]');
                    if (stopBtn) {
                        stopBtn.textContent = 'Stop';
                        stopBtn.dataset.action = 'stop';
                        stopBtn.classList.remove('btn-secondary');
                        stopBtn.classList.add('btn-danger');
                        stopBtn.disabled = false;
                    }
                } else if (box.dataset.state === 'running' && !running) {
                    // Just transitioned from running → stopped: keep visible,
                    // swap Stop → Dismiss so the user can confirm and clear it manually.
                    box.dataset.state = 'finished';
                    var btn = box.querySelector('button[data-action="stop"]');
                    if (btn) {
                        btn.textContent = 'Dismiss';
                        btn.dataset.action = 'dismiss';
                        btn.classList.remove('btn-danger');
                        btn.classList.add('btn-secondary');
                        btn.disabled = false;
                    }
                } else if (box.dataset.state !== 'finished') {
                    // No prior activity for this stage: keep hidden, clear log
                    box.hidden = true;
                    var log = box.querySelector('[data-log-list="' + stage + '"]');
                    if (log) log.innerHTML = '';
                    lastMessageKeys[stage] = null;
                }
                // If state === 'finished', leave it visible until user clicks Dismiss.
            });
        },

        updateProgressBar: function (status) {
            if (!status.running || !status.stage) return;
            var stage = status.stage;
            var p = status.progress || {};
            var current = p.current || 0;
            var total = p.total || 0;
            var percent = (typeof p.percent === 'number') ? p.percent : (total > 0 ? (current / total) * 100 : 0);
            percent = Math.max(0, Math.min(100, percent));

            var fill = document.querySelector('[data-progress-fill="' + stage + '"]');
            var count = document.querySelector('[data-progress-count="' + stage + '"]');
            var pct = document.querySelector('[data-progress-percent="' + stage + '"]');
            var bar = fill && fill.parentElement;

            if (fill) fill.style.width = percent.toFixed(1) + '%';
            if (count) setText(count, current + ' of ' + total);
            if (pct) setText(pct, percent.toFixed(0) + '%');
            if (bar) bar.setAttribute('aria-valuenow', percent.toFixed(0));
        },

        appendMessages: function (status) {
            if (!status.running || !status.stage) return;
            var stage = status.stage;
            var list = document.querySelector('[data-log-list="' + stage + '"]');
            if (!list) return;

            var messages = status.messages || [];
            if (!messages.length) return;

            var recent = messages.slice(-MAX_LOG_MESSAGES);
            var lastKey = lastMessageKeys[stage];
            var startIdx = 0;

            if (lastKey) {
                for (var i = recent.length - 1; i >= 0; i--) {
                    if (messageKey(recent[i]) === lastKey) {
                        startIdx = i + 1;
                        break;
                    }
                }
            }

            for (var j = startIdx; j < recent.length; j++) {
                var msg = recent[j];
                var li = document.createElement('li');
                var level = (msg.level || 'info').toLowerCase();
                li.className = 'log-item log-' + level;

                var timeSpan = document.createElement('span');
                timeSpan.className = 'log-time';
                timeSpan.textContent = formatTime(msg.timestamp);

                var textSpan = document.createElement('span');
                textSpan.className = 'log-text';
                textSpan.textContent = msg.text || '';

                li.appendChild(timeSpan);
                li.appendChild(textSpan);
                list.appendChild(li);
            }

            // Trim to MAX_LOG_MESSAGES
            while (list.children.length > MAX_LOG_MESSAGES) {
                list.removeChild(list.firstChild);
            }

            // Auto-scroll
            list.scrollTop = list.scrollHeight;

            if (recent.length > 0) {
                lastMessageKeys[stage] = messageKey(recent[recent.length - 1]);
            }
        },

        updateFooter: function (status) {
            var bar = el('#job-status-bar');
            var text = el('#job-status-text');
            var stop = el('#job-stop-btn');
            if (!bar) return;

            if (status.running && status.stage) {
                bar.hidden = false;
                var p = status.progress || {};
                var label = 'Stage ' + capitalize(status.stage) + ' running';
                if (p.total) label += ' — ' + (p.current || 0) + ' of ' + p.total;
                if (status.elapsed_seconds != null) label += ' · ' + formatElapsed(status.elapsed_seconds);
                setText(text, label);
                if (stop) stop.disabled = false;
            } else {
                bar.hidden = true;
                if (stop) stop.disabled = true;
            }
        },

        applyStatus: function (status) {
            UI.updateStats(status.stats_summary);
            UI.showOnlyRunningProgress(status);
            UI.updateStageBadges(status);
            UI.updateStageDisabledStates(status);
            UI.updateProgressBar(status);
            UI.appendMessages(status);
            UI.updateFooter(status);
        }
    };

    function capitalize(s) {
        if (!s) return '';
        return s.charAt(0).toUpperCase() + s.slice(1);
    }

    function formatElapsed(seconds) {
        seconds = Math.max(0, Math.floor(seconds));
        var m = Math.floor(seconds / 60);
        var s = seconds % 60;
        if (m === 0) return s + 's';
        return m + 'm ' + String(s).padStart(2, '0') + 's';
    }

    /* ------------------------------------------------------------
       Polling loop
       ------------------------------------------------------------ */
    var pollTimer = null;
    var currentInterval = POLL_IDLE_MS;
    var inFlight = false;

    function scheduleNext(ms) {
        if (pollTimer) clearTimeout(pollTimer);
        pollTimer = setTimeout(pollOnce, ms);
    }

    function pollOnce() {
        if (inFlight) {
            scheduleNext(currentInterval);
            return;
        }
        inFlight = true;
        var statusP = API.getStatus();
        // Fetch usage in parallel; tolerate failures (e.g. endpoint missing) without blocking status.
        var usageP = API.getUsage().catch(function () { return null; });

        Promise.all([statusP, usageP]).then(function (results) {
            inFlight = false;
            var status = results[0];
            var usage = results[1];
            UI.applyStatus(status);
            if (usage) UI.updateUsageWidget(usage);
            currentInterval = status.running ? POLL_RUNNING_MS : POLL_IDLE_MS;
            scheduleNext(currentInterval);
        }).catch(function () {
            inFlight = false;
            currentInterval = POLL_IDLE_MS;
            scheduleNext(currentInterval);
        });
    }

    function startPolling() {
        pollOnce();
    }

    /* ------------------------------------------------------------
       Event handlers
       ------------------------------------------------------------ */
    function handleRunClick(e) {
        var btn = e.currentTarget;
        var stage = btn.getAttribute('data-stage');
        if (!stage || btn.disabled) return;

        btn.disabled = true;
        var originalLabel = btn.textContent;
        btn.textContent = 'Starting…';

        API.runStage(stage).then(function (result) {
            btn.textContent = originalLabel;
            if (result.status === 202) {
                currentInterval = POLL_RUNNING_MS;
                pollOnce();
            } else if (result.status === 409) {
                window.alert('Another stage is running.');
                btn.disabled = false;
            } else {
                var msg = (result.body && result.body.error) ? result.body.error : ('Failed to start (HTTP ' + result.status + ')');
                window.alert(msg);
                btn.disabled = false;
            }
        }).catch(function (err) {
            btn.textContent = originalLabel;
            btn.disabled = false;
            window.alert('Network error: ' + (err && err.message ? err.message : 'unknown'));
        });
    }

    function handleStopClick(e) {
        var btn = e.currentTarget;
        if (btn.disabled) return;
        var ok = window.confirm('Stop the running stage? It will finish the current batch first.');
        if (!ok) return;

        // Visual feedback: show "Stopping..." until backend confirms running=false.
        btn.disabled = true;
        btn.textContent = 'Stopping...';
        API.stop().then(function () {
            currentInterval = POLL_RUNNING_MS;
            pollOnce();
        }).catch(function () {
            btn.disabled = false;
            btn.textContent = 'Stop';
        });
    }

    function handleDismissClick(e) {
        var btn = e.currentTarget;
        var box = btn.closest('[data-stage-progress]');
        if (!box) return;
        box.hidden = true;
        box.dataset.state = '';
        var log = box.querySelector('[data-log-list]');
        if (log) log.innerHTML = '';
        var stage = box.dataset.stageProgress;
        if (stage) lastMessageKeys[stage] = null;
    }

    function bindHandlers() {
        els('button[data-action="run"]').forEach(function (btn) {
            btn.addEventListener('click', handleRunClick);
        });
        // Single delegated handler since the same button alternates between Stop/Dismiss roles.
        document.addEventListener('click', function (e) {
            var btn = e.target.closest('button');
            if (!btn) return;
            var action = btn.dataset.action;
            if (action === 'stop') handleStopClick({currentTarget: btn});
            else if (action === 'dismiss') handleDismissClick({currentTarget: btn});
        });
    }

    /* ------------------------------------------------------------
       Init
       ------------------------------------------------------------ */
    function init() {
        // Always wire up footer stop button (job status bar shows on every page when running)
        var footerStop = el('#job-stop-btn');
        if (footerStop) footerStop.addEventListener('click', handleStopClick);

        var dashboard = document.querySelector('[data-page="dashboard"]');
        if (!dashboard) {
            // Non-dashboard pages: poll only the footer status bar at the slow interval.
            startFooterOnlyPolling();
            return;
        }
        bindHandlers();
        startPolling();
    }

    function startFooterOnlyPolling() {
        function tick() {
            API.getStatus().then(function (status) {
                UI.updateFooter(status);
                setTimeout(tick, status.running ? POLL_RUNNING_MS : POLL_IDLE_MS);
            }).catch(function () {
                setTimeout(tick, POLL_IDLE_MS);
            });
        }
        tick();
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();

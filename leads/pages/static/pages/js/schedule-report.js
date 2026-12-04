(function () {
    const root = document.querySelector('.schedule-report');
    if (!root) return;

    const form = root.querySelector('.schedule-report__filters');
    const companySelect = root.querySelector('.schedule-report__company-select');
    const companyButton = root.querySelector('.schedule-report__company-button');
    const companyPanel = root.querySelector('.schedule-report__company-panel');
    const companySearch = root.querySelector('.schedule-report__company-search');
    const companyLabel = root.querySelector('[data-company-selection-label]');
    const companyHelp = root.querySelector('[data-company-selection-help]');
    const companyChecks = Array.from(
        root.querySelectorAll('.schedule-report__company-option input'),
    );
    const maxCompanies = 5;

    function updateCompanySummary() {
        const selected = companyChecks.filter(function (check) {
            return check.checked;
        });
        if (selected.length === 0) {
            companyLabel.textContent = 'Selecionar empreendimentos';
            companyHelp.textContent = 'Selecione até cinco empreendimentos.';
        } else if (selected.length === 1) {
            companyLabel.textContent = selected[0].parentElement
                .querySelector('span').textContent.trim();
            companyHelp.textContent = '1 de 5 empreendimentos selecionados.';
        } else {
            companyLabel.textContent = `${selected.length} empreendimentos selecionados`;
            companyHelp.textContent = `${selected.length} de 5 empreendimentos selecionados.`;
        }
    }

    companyChecks.forEach(function (check) {
        check.addEventListener('change', function () {
            const selectedCount = companyChecks.filter(function (item) {
                return item.checked;
            }).length;
            if (check.checked && selectedCount > maxCompanies) {
                check.checked = false;
                companyHelp.textContent = 'Você pode selecionar até cinco empreendimentos.';
            } else {
                updateCompanySummary();
            }
        });
    });
    updateCompanySummary();

    companyButton.addEventListener('click', function () {
        const open = companyButton.getAttribute('aria-expanded') !== 'true';
        if (open) closeChannelPanel(false);
        companyButton.setAttribute('aria-expanded', String(open));
        companyPanel.hidden = !open;
        if (open && companySearch) companySearch.focus();
    });

    companyPanel.addEventListener('click', function (event) {
        event.stopPropagation();
    });

    document.addEventListener('click', function (event) {
        if (companySelect && !companySelect.contains(event.target)) {
            companyPanel.hidden = true;
            companyButton.setAttribute('aria-expanded', 'false');
        }
    });

    document.addEventListener('keydown', function (event) {
        if (event.key === 'Escape' && companyButton.getAttribute('aria-expanded') === 'true') {
            companyPanel.hidden = true;
            companyButton.setAttribute('aria-expanded', 'false');
            companyButton.focus();
        }
    });

    if (companySearch) {
        companySearch.addEventListener('input', function () {
            const term = companySearch.value.trim().toLowerCase();
            root.querySelectorAll('.schedule-report__company-option').forEach(
                function (option) {
                    option.hidden = !option.textContent.trim().toLowerCase().includes(term);
                },
            );
        });
    }

    const clearButton = root.querySelector('[data-company-clear]');
    if (clearButton) {
        clearButton.addEventListener('click', function () {
            companyChecks.forEach(function (check) {
                check.checked = false;
            });
            updateCompanySummary();
            if (companySearch) {
                companySearch.value = '';
                companyChecks.forEach(function (check) {
                    check.closest('.schedule-report__company-option').hidden = false;
                });
            }
        });
    }

    const channelControl = root.querySelector('[data-channel-control]');
    const channelSelect = root.querySelector('.schedule-report__channel-select');
    const channelButton = root.querySelector('[data-channel-button]');
    const channelLabel = root.querySelector('[data-channel-label]');
    const channelClear = root.querySelector('[data-channel-clear]');
    const channelPanel = root.querySelector('[data-channel-panel]');
    const channelSearch = root.querySelector('[data-channel-search]');
    const channelList = root.querySelector('[data-channel-list]');
    const channelEmpty = root.querySelector('[data-channel-empty]');
    const channelFieldLabel = root.querySelector('#schedule-report-channel-label');
    const channelOptionButtons = [];
    const channelGroups = [];

    function closeChannelPanel(restoreFocus) {
        if (!channelPanel || !channelButton) return;
        channelPanel.hidden = true;
        channelButton.setAttribute('aria-expanded', 'false');
        if (restoreFocus) channelButton.focus();
    }

    function closeCompanyPanel() {
        if (!companyPanel || !companyButton) return;
        companyPanel.hidden = true;
        companyButton.setAttribute('aria-expanded', 'false');
    }

    function syncChannelUI() {
        if (!channelSelect) return;
        const selectedOption = channelSelect.options
            ? channelSelect.options[channelSelect.selectedIndex]
            : null;
        const hasValue = channelSelect.value !== '';
        channelSelect.classList.toggle('is-selected', hasValue);
        if (channelButton) {
            channelButton.classList.toggle('is-selected', hasValue);
        }
        if (channelLabel && selectedOption) {
            channelLabel.textContent = selectedOption.textContent.trim();
        }
        if (channelClear) {
            channelClear.hidden = !hasValue;
        }
        channelOptionButtons.forEach(function (item) {
            const active = item.dataset.value === channelSelect.value;
            item.classList.toggle('is-active', active);
            item.setAttribute('aria-selected', String(active));
        });
    }

    function createChannelOption(option, isCampaign) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'schedule-report__channel-option';
        btn.setAttribute('role', 'option');
        btn.dataset.value = option.value;
        btn.dataset.searchText = option.textContent.trim().toLowerCase();

        const text = document.createElement('span');
        text.className = 'schedule-report__channel-option-text';
        text.textContent = option.textContent.trim();
        btn.appendChild(text);

        if (isCampaign) {
            const badge = document.createElement('span');
            badge.className = 'schedule-report__channel-option-badge';
            badge.textContent = 'Campanha';
            btn.appendChild(badge);
        }

        const check = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        check.setAttribute('class', 'schedule-report__channel-check');
        check.setAttribute('width', '15');
        check.setAttribute('height', '15');
        check.setAttribute('viewBox', '0 0 16 16');
        check.setAttribute('fill', 'none');
        check.setAttribute('aria-hidden', 'true');
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        path.setAttribute('d', 'M3.5 8.5L6.5 11.5L12.5 5');
        path.setAttribute('stroke', 'currentColor');
        path.setAttribute('stroke-width', '2');
        path.setAttribute('stroke-linecap', 'round');
        path.setAttribute('stroke-linejoin', 'round');
        check.appendChild(path);
        btn.appendChild(check);

        btn.addEventListener('click', function () {
            channelSelect.value = option.value;
            channelSelect.dispatchEvent(new Event('change', { bubbles: true }));
            closeChannelPanel(true);
        });

        channelOptionButtons.push(btn);
        return btn;
    }

    if (channelSelect) {
        channelSelect.addEventListener('change', syncChannelUI);
    }

    if (channelControl && channelSelect && channelButton && channelPanel && channelList && channelSelect.children) {
        const directOptions = Array.from(channelSelect.children).filter(function (el) {
            return el.tagName === 'OPTION';
        });
        const optgroups = Array.from(channelSelect.children).filter(function (el) {
            return el.tagName === 'OPTGROUP';
        });

        const allOption = directOptions.find(function (opt) { return opt.value === ''; });
        const fixedChannels = directOptions.filter(function (opt) { return opt.value !== ''; });

        if (allOption) {
            channelList.appendChild(createChannelOption(allOption, false));
        }

        if (fixedChannels.length > 0) {
            const groupHeading = document.createElement('div');
            groupHeading.className = 'schedule-report__channel-group';
            groupHeading.textContent = 'Canais de aquisição';
            const groupItems = fixedChannels.map(function (opt) {
                return createChannelOption(opt, false);
            });
            channelList.appendChild(groupHeading);
            groupItems.forEach(function (btn) { channelList.appendChild(btn); });
            channelGroups.push({ heading: groupHeading, items: groupItems });
        }

        optgroups.forEach(function (group) {
            const groupHeading = document.createElement('div');
            groupHeading.className = 'schedule-report__channel-group';
            groupHeading.textContent = group.label;
            const groupItems = Array.from(group.children).map(function (opt) {
                return createChannelOption(opt, true);
            });
            channelList.appendChild(groupHeading);
            groupItems.forEach(function (btn) { channelList.appendChild(btn); });
            channelGroups.push({ heading: groupHeading, items: groupItems });
        });

        channelControl.classList.add('is-enhanced');
        syncChannelUI();

        function filterChannelOptions(rawTerm) {
            const term = rawTerm.trim().toLowerCase();
            let visibleCount = 0;
            channelOptionButtons.forEach(function (btn) {
                const match = !term || btn.dataset.searchText.includes(term);
                btn.hidden = !match;
                if (match) visibleCount += 1;
            });
            channelGroups.forEach(function (group) {
                const hasVisible = group.items.some(function (btn) { return !btn.hidden; });
                group.heading.hidden = !hasVisible;
            });
            if (channelEmpty) {
                channelEmpty.hidden = visibleCount > 0;
            }
        }

        function openChannelPanel() {
            closeCompanyPanel();
            channelButton.setAttribute('aria-expanded', 'true');
            channelPanel.hidden = false;
            if (channelSearch) {
                channelSearch.value = '';
                filterChannelOptions('');
                channelSearch.focus();
            }
        }

        channelButton.addEventListener('click', function () {
            if (channelButton.getAttribute('aria-expanded') === 'true') {
                closeChannelPanel(false);
            } else {
                openChannelPanel();
            }
        });

        if (channelFieldLabel) {
            channelFieldLabel.addEventListener('click', function (event) {
                event.preventDefault();
                channelButton.focus();
                if (channelButton.getAttribute('aria-expanded') !== 'true') {
                    openChannelPanel();
                }
            });
        }

        if (channelClear) {
            channelClear.addEventListener('click', function (event) {
                event.stopPropagation();
                channelSelect.value = '';
                channelSelect.dispatchEvent(new Event('change', { bubbles: true }));
                closeChannelPanel(false);
            });
        }

        channelPanel.addEventListener('click', function (event) {
            event.stopPropagation();
        });

        if (channelSearch) {
            channelSearch.addEventListener('input', function () {
                filterChannelOptions(channelSearch.value);
            });
            channelSearch.addEventListener('keydown', function (event) {
                if (event.key === 'ArrowDown') {
                    event.preventDefault();
                    const first = channelOptionButtons.find(function (btn) { return !btn.hidden; });
                    if (first) first.focus();
                } else if (event.key === 'Enter') {
                    const visible = channelOptionButtons.filter(function (btn) { return !btn.hidden; });
                    if (visible.length === 1) {
                        event.preventDefault();
                        visible[0].click();
                    }
                }
            });
        }

        channelList.addEventListener('keydown', function (event) {
            const visible = channelOptionButtons.filter(function (btn) { return !btn.hidden; });
            const index = visible.indexOf(document.activeElement);
            if (index === -1) return;
            if (event.key === 'ArrowDown') {
                event.preventDefault();
                visible[(index + 1) % visible.length].focus();
            } else if (event.key === 'ArrowUp') {
                event.preventDefault();
                if (index === 0 && channelSearch) {
                    channelSearch.focus();
                } else {
                    visible[(index - 1 + visible.length) % visible.length].focus();
                }
            }
        });

        document.addEventListener('click', function (event) {
            if (!channelControl.contains(event.target)) {
                closeChannelPanel(false);
            }
        });

        document.addEventListener('keydown', function (event) {
            if (event.key === 'Escape' && channelButton.getAttribute('aria-expanded') === 'true') {
                closeChannelPanel(true);
            }
        });
    }

    function toggleTvMode(enabled) {
        const params = new URLSearchParams(new FormData(form));
        params.set('tv', enabled ? '1' : '0');
        window.location.assign(`${form.action}?${params.toString()}`);
    }

    root.querySelectorAll('[data-tv-toggle]').forEach(function (button) {
        button.addEventListener('click', function () {
            toggleTvMode(root.dataset.tvMode !== 'true');
        });
    });

    let results = root.querySelector('[data-report-results]');
    let seconds = Number(results.dataset.refreshSeconds);
    let timer;
    let running = false;
    let stopped = false;
    let failures = 0;

    function scheduleRefresh() {
        window.clearTimeout(timer);
        if (stopped || running || document.hidden || !Number.isInteger(seconds)
            || seconds < 5 || seconds > 86400) return;
        const delay = failures ? Math.max(seconds, Math.min(300, 5 * 2 ** failures)) : seconds;
        timer = window.setTimeout(refreshResults, delay * 1000);
    }

    function canReplaceResults() {
        return !document.hidden && !results.contains(document.activeElement);
    }

    async function refreshResults() {
        if (!canReplaceResults()) {
            scheduleRefresh();
            return;
        }

        running = true;
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 15000);
        try {
            const response = await fetch(root.dataset.refreshUrl, {
                cache: 'no-store',
                credentials: 'same-origin',
                signal: controller.signal,
            });
            if (response.redirected || [400, 401, 403, 404].includes(response.status)) {
                stopped = true;
                return;
            }
            if (!response.ok) throw new Error('Refresh indisponível');
            const html = new DOMParser().parseFromString(await response.text(), 'text/html');
            const next = html.querySelector('[data-report-results]');
            if (!next) throw new Error('Resultados não encontrados');
            seconds = Number(next.dataset.refreshSeconds);
            failures = 0;
            if (canReplaceResults()) {
                results.replaceWith(next);
                results = next;
            }
        } catch {
            failures = Math.min(failures + 1, 6);
        } finally {
            window.clearTimeout(timeout);
            running = false;
            scheduleRefresh();
        }
    }

    document.addEventListener('visibilitychange', scheduleRefresh);
    scheduleRefresh();
})();

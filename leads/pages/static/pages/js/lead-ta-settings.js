(function () {
    document.querySelectorAll('.ta-control').forEach(function (control) {
        if (control.dataset.taBound === 'true') return;
        control.dataset.taBound = 'true';

        const enabled = control.querySelector('[data-ta-enabled]');
        const minutes = control.querySelector('[data-ta-minutes]');
        const feedback = control.querySelector('[data-ta-feedback]');
        const status = control.querySelector('[data-ta-status]');
        const token = control.querySelector('[name=csrfmiddlewaretoken]').value;
        const company = control.dataset.company;
        let state = {
            enabled: control.dataset.enabled === 'true',
            minutes: control.dataset.minutes ? Number(control.dataset.minutes) : null,
            version: Number(control.dataset.version),
            can_adjust: control.dataset.canAdjust !== 'false'
        };
        let busy = false;
        let refreshing = false;
        let sequence = 0;
        let notice = '';

        function render(updateInput) {
            enabled.checked = state.enabled;
            if (updateInput && state.minutes !== null) minutes.value = state.minutes;
            if (status) {
                const label = state.enabled ? 'TA ativado' : 'TA desativado';
                status.classList.toggle('is-active', state.enabled);
                status.classList.toggle('is-inactive', !state.enabled);
                status.setAttribute('aria-label', label);
                status.title = label;
            }
            enabled.disabled = !state.can_adjust;
            minutes.disabled = !state.can_adjust;
            if (!state.can_adjust) {
                feedback.textContent = 'Não é permitido ajustar o TA fora do horário programado.';
                return;
            }
            feedback.textContent = notice;
        }

        async function refresh(preserveInput) {
            if (busy || refreshing || document.hidden) return;
            refreshing = true;
            const requestSequence = sequence;
            const controller = new AbortController();
            const timeout = window.setTimeout(function () { controller.abort(); }, 8000);
            try {
                const response = await fetch('/settings/distributions/ta/status/?company=' + encodeURIComponent(company), {
                    credentials: 'same-origin',
                    cache: 'no-store',
                    signal: controller.signal
                });
                if (!response.ok) throw new Error('status');
                const result = await response.json();
                if (busy || requestSequence !== sequence) return;
                if (document.activeElement === minutes && result.version !== state.version && !preserveInput) {
                    notice = 'Outra tela alterou o TA. Confira os valores antes de salvar.';
                    feedback.textContent = notice;
                    return;
                }
                state = result;
                render(!preserveInput && !notice && document.activeElement !== minutes);
            } catch (error) {
                if (!busy && requestSequence === sequence) {
                    feedback.textContent = notice || 'Não foi possível consultar o TA. O ícone mostra o último estado confirmado.';
                }
            } finally {
                window.clearTimeout(timeout);
                refreshing = false;
            }
        }

        async function save() {
            if (busy || !state.can_adjust) return;
            const value = minutes.value.trim();
            if (enabled.checked && (!/^\d+$/.test(value) || Number(value) < 5)) {
                enabled.checked = state.enabled;
                notice = 'Informe minutos inteiros a partir de 5.';
                feedback.textContent = notice;
                return;
            }
            const body = new URLSearchParams({
                company: company,
                enabled: String(enabled.checked),
                minutes: value,
                expected_version: String(state.version)
            });
            busy = true;
            sequence += 1;
            notice = '';
            enabled.disabled = true;
            minutes.disabled = true;
            feedback.textContent = 'Salvando...';
            let reconcile = false;
            const controller = new AbortController();
            const timeout = window.setTimeout(function () { controller.abort(); }, 12000);
            try {
                const response = await fetch('/settings/distributions/ta/', {
                    method: 'POST',
                    credentials: 'same-origin',
                    signal: controller.signal,
                    headers: {
                        'X-CSRFToken': token,
                        'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'
                    },
                    body: body.toString()
                });
                if (response.status === 503) {
                    notice = 'A operação não foi concluída. Aguarde e tente novamente.';
                    reconcile = true;
                } else if (response.status === 409) {
                    notice = 'Outra tela alterou o TA. Confira os valores e tente novamente.';
                    reconcile = true;
                } else if (response.status === 403) {
                    notice = 'Não foi possível alterar o TA. Confira sua permissão e o horário programado.';
                    reconcile = true;
                } else if (response.status === 400) {
                    notice = 'Confira os minutos informados. O mínimo é 5.';
                } else if (!response.ok) {
                    notice = 'Não foi possível confirmar o salvamento. Confira o estado antes de tentar novamente.';
                    reconcile = true;
                } else {
                    state = await response.json();
                    render(true);
                }
            } catch (error) {
                notice = 'A conexão falhou. Não foi possível confirmar o salvamento. Confira o estado antes de tentar novamente.';
                reconcile = true;
            } finally {
                window.clearTimeout(timeout);
                busy = false;
                enabled.checked = state.enabled;
                enabled.disabled = !state.can_adjust;
                minutes.disabled = !state.can_adjust;
                feedback.textContent = notice || (
                    state.can_adjust ? '' : 'Não é permitido ajustar o TA fora do horário programado.'
                );
            }
            if (reconcile) {
                await refresh(true);
                feedback.textContent = notice;
            }
        }

        enabled.addEventListener('change', save);
        minutes.addEventListener('change', function () {
            if (enabled.checked) save();
        });
        minutes.addEventListener('keydown', function (event) {
            if (event.key === 'Enter') {
                event.preventDefault();
                minutes.blur();
            }
        });
        window.addEventListener('focus', function () { refresh(false); });
        document.addEventListener('visibilitychange', function () {
            if (!document.hidden) refresh(false);
        });
        render(false);
        refresh(false);
        window.setInterval(function () { refresh(false); }, 3000);
    });
})();

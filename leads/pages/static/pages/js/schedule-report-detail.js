(() => {
    const palette = ['#1d5594', '#1d8a7a', '#d97736', '#4c7c3f', '#6c5ce7', '#2f7ea1', '#b84c5c'];
    document.querySelectorAll('.schedule-detail [data-chart]').forEach((chart) => {
        const items = Array.from(chart.querySelectorAll('[data-total]'));
        const total = items.reduce((sum, item) => sum + Number(item.dataset.total), 0);
        const totalEl = chart.querySelector('[data-pie-total]');
        if (totalEl) totalEl.textContent = String(total);
        if (!total) return;

        const pie = chart.querySelector('[data-pie]');
        let accumulated = 0;
        const stops = items.map((item) => {
            const value = Number(item.dataset.total);
            const key = Number(item.dataset.key);
            const color = key ? palette[key % palette.length] : '#94a3b8';
            const start = 100 * accumulated / total;
            accumulated += value;
            item.style.setProperty('--swatch', color);
            const pctEl = item.querySelector('[data-pct]');
            if (pctEl) pctEl.textContent = `${Math.round((value * 100) / total)}%`;
            const end = 100 * accumulated / total;
            return `${color} ${start}% ${end}%`;
        });
        if (items.length === 1) {
            pie.style.backgroundColor = items[0].style.getPropertyValue('--swatch');
        } else {
            pie.style.backgroundImage = `conic-gradient(${stops.join(', ')})`;
        }
    });
})();

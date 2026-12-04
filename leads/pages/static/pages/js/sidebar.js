(function () {
    "use strict";

    const shell = document.querySelector(".proxia-shell");
    const sidebar = document.getElementById("proxia-sidebar");
    const drawer = document.getElementById("proxia-drawer");
    const toggle = document.getElementById("proxia-menu-toggle");
    const close = document.getElementById("proxia-drawer-close");
    if (!shell || !sidebar || !drawer || !toggle || !close) return;

    const toggleLabel = toggle.querySelector("span:last-child");
    const mobile = window.matchMedia("(max-width: 1100px)");
    const supportsDrawer = typeof drawer.showModal === "function";
    let desktopExpanded = true;

    function syncToggle() {
        const expanded = mobile.matches ? drawer.open : desktopExpanded;
        toggle.hidden = mobile.matches && !supportsDrawer;
        toggle.setAttribute("aria-controls", mobile.matches ? drawer.id : sidebar.id);
        toggle.setAttribute("aria-expanded", String(Boolean(expanded)));
        toggleLabel.textContent = mobile.matches ? "Menu" :
            (desktopExpanded ? "Ocultar menu" : "Mostrar menu");
    }

    function closeDrawer() {
        if (!drawer.open) return;
        drawer.close();
        document.body.classList.remove("proxia-drawer-open");
        syncToggle();
    }

    function syncLayout() {
        const focusWasInSidebar = sidebar.contains(document.activeElement);
        const useDrawer = mobile.matches && supportsDrawer;
        closeDrawer();
        sidebar.hidden = !mobile.matches && !desktopExpanded;
        close.hidden = !useDrawer;
        shell.classList.toggle("proxia-shell--expanded", !mobile.matches && desktopExpanded);

        const parent = useDrawer ? drawer : shell;
        if (sidebar.parentElement !== parent) {
            if (useDrawer) drawer.appendChild(sidebar);
            else shell.insertBefore(sidebar, shell.querySelector(".proxia-workspace"));
        }

        syncToggle();
        if (focusWasInSidebar && !toggle.hidden) toggle.focus();
    }

    const current = sidebar.dataset.currentRoute;
    let active = sidebar.querySelector('a[aria-current="page"]');
    if (!active && current) {
        active = Array.from(sidebar.querySelectorAll("[data-proxia-related]")).find(function (item) {
            return item.dataset.proxiaRelated.split(" ").includes(current);
        });
        if (active && active.matches("a")) active.setAttribute("aria-current", "location");
        else if (active) active.setAttribute("data-proxia-section-current", "");
    }
    const group = active && active.closest(".proxia-nav-group");
    if (group) {
        group.open = true;
        group.setAttribute("data-proxia-current-group", "");
    }

    toggle.addEventListener("click", function () {
        if (!mobile.matches) {
            desktopExpanded = !desktopExpanded;
            syncLayout();
        } else if (supportsDrawer && !drawer.open) {
            toggle.focus({ preventScroll: true });
            drawer.showModal();
            document.body.classList.add("proxia-drawer-open");
            syncToggle();
        }
    });
    close.addEventListener("click", closeDrawer);
    drawer.addEventListener("cancel", function (event) {
        event.preventDefault();
        closeDrawer();
    });
    drawer.addEventListener("click", function (event) {
        if (event.target !== drawer) return;
        const bounds = drawer.getBoundingClientRect();
        if (event.clientX < bounds.left || event.clientX >= bounds.right ||
            event.clientY < bounds.top || event.clientY >= bounds.bottom) {
            closeDrawer();
        }
    });

    const dutyButton = sidebar.querySelector("[data-proxia-duty]");
    if (dutyButton) {
        dutyButton.addEventListener("click", function () {
            const modal = document.getElementById("duty_modal");
            const $ = window.jQuery;
            if (!modal || !$ || typeof $.fn.modal !== "function") return;
            closeDrawer();
            $(modal).one("hidden.bs.modal", function () {
                const group = dutyButton.closest("details");
                if (!sidebar.hidden && sidebar.parentElement === shell && group && group.open) {
                    dutyButton.focus();
                } else if (!toggle.hidden) {
                    toggle.focus();
                }
            }).modal("show");
        });
    }

    if (mobile.addEventListener) mobile.addEventListener("change", syncLayout);
    else mobile.addListener(syncLayout);
    syncLayout();
})();

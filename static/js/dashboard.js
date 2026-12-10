const sidebar = document.querySelector("#workspace-sidebar");
const sidebarToggle = document.querySelector(".sidebar-toggle");
const sidebarScrim = document.querySelector("[data-sidebar-scrim]");
const searchForm = document.querySelector("#workspace-search");
const mobileSearchToggle = document.querySelector(".mobile-search-toggle");
const notificationMenu = document.querySelector("#notification-menu");
const notificationToggle = document.querySelector("[data-notification-toggle]");
const notificationPanel = document.querySelector("#notification-panel");
const notificationBackdrop = document.querySelector("[data-notification-backdrop]");
const notificationClose = document.querySelector("[data-notification-close]");
const notificationContent = document.querySelector("[data-notification-content]");
const notificationCount = document.querySelector("[data-notification-count]");
const notificationTotal = document.querySelector("[data-notification-total]");
const notificationNearest = document.querySelector("[data-notification-nearest]");
const notificationNearestLabel = document.querySelector("[data-notification-nearest-label]");

if (
  notificationMenu &&
  notificationToggle &&
  notificationPanel &&
  notificationBackdrop &&
  notificationClose &&
  notificationContent &&
  notificationCount &&
  notificationTotal &&
  notificationNearest &&
  notificationNearestLabel
) {
  let lastNotificationLoad = 0;
  let isNotificationLoading = false;

  const setNotificationOpen = (isOpen, restoreFocus = false) => {
    notificationPanel.classList.toggle("is-open", isOpen);
    notificationBackdrop.classList.toggle("is-open", isOpen);
    notificationPanel.setAttribute("aria-hidden", String(!isOpen));
    notificationBackdrop.setAttribute("aria-hidden", String(!isOpen));
    notificationToggle.setAttribute("aria-expanded", String(isOpen));
    document.body.classList.toggle("notification-open", isOpen);
    if (isOpen) notificationClose.focus();
    else if (restoreFocus) notificationToggle.focus();
  };

  const loadNotifications = async () => {
    if (isNotificationLoading) return;
    isNotificationLoading = true;
    notificationPanel.setAttribute("aria-busy", "true");
    notificationContent.replaceChildren();
    const loadingMessage = document.createElement("p");
    loadingMessage.className = "notification-empty";
    loadingMessage.textContent = "Checking upcoming expiries…";
    notificationContent.append(loadingMessage);
    notificationTotal.textContent = "…";
    notificationNearest.textContent = "—";
    notificationNearestLabel.textContent = "Checking schedule";

    try {
      const response = await fetch(notificationContent.dataset.endpoint, {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) throw new Error("Notification request failed.");

      const payload = await response.json();
      if (!Array.isArray(payload.notifications) || !Number.isInteger(payload.count)) {
        throw new Error("Notification response was invalid.");
      }

      notificationCount.hidden = payload.count === 0;
      notificationCount.textContent = payload.count > 99 ? "99+" : String(payload.count);
      notificationToggle.setAttribute(
        "aria-label",
        payload.count ? `${payload.count} documents expiring soon` : "Notifications",
      );
      notificationTotal.textContent = String(payload.count);

      const nearestExpiry = payload.notifications.reduce(
        (nearest, item) => (nearest === null || item.days_until < nearest.days_until ? item : nearest),
        null,
      );
      if (nearestExpiry) {
        notificationNearest.textContent =
          nearestExpiry.days_until < 0
            ? "Expired"
            : nearestExpiry.days_until === 0
              ? "Today"
              : `${nearestExpiry.days_until}d`;
        notificationNearestLabel.textContent =
          nearestExpiry.days_until < 0
            ? "past expiry date"
            : nearestExpiry.days_until === 0
              ? "expires today"
              : "until nearest expiry";
      } else {
        notificationNearest.textContent = "—";
        notificationNearestLabel.textContent = "No upcoming expiry";
      }
      notificationContent.replaceChildren();

      if (payload.notifications.length === 0) {
        const emptyState = document.createElement("p");
        emptyState.className = "notification-empty";
        emptyState.textContent = "You’re all clear. No documents expire in the next 30 days.";
        notificationContent.append(emptyState);
      } else {
        const list = document.createElement("ul");
        list.className = "notification-list";
        payload.notifications.forEach((item) => {
          if (
            typeof item.name !== "string" ||
            typeof item.expiry_date !== "string" ||
            !Number.isInteger(item.days_until) ||
            typeof item.url !== "string" ||
            !item.url.startsWith("/") ||
            item.url.startsWith("//")
          ) {
            throw new Error("Notification item was invalid.");
          }

          const expiryDate = new Date(`${item.expiry_date}T00:00:00`);
          if (Number.isNaN(expiryDate.getTime())) throw new Error("Expiry date was invalid.");

          const listItem = document.createElement("li");
          const link = document.createElement("a");
          link.className = "notification-item";
          link.href = item.url;

          const icon = document.createElement("span");
          icon.className = "notification-item-icon";
          icon.setAttribute("aria-hidden", "true");
          icon.textContent = "◷";

          const copy = document.createElement("span");
          copy.className = "notification-item-copy";
          const name = document.createElement("strong");
          name.textContent = item.name;
          const date = document.createElement("small");
          date.textContent = `Expires ${expiryDate.toLocaleDateString(undefined, {
            month: "short",
            day: "numeric",
            year: "numeric",
          })}`;
          copy.append(name, date);

          const days = document.createElement("span");
          days.className = "notification-item-days";
          days.textContent =
            item.days_until < 0
              ? "Expired"
              : item.days_until === 0
                ? "Today"
                : `${item.days_until}d left`;

          link.append(icon, copy, days);
          listItem.append(link);
          list.append(listItem);
        });
        notificationContent.append(list);
      }
      lastNotificationLoad = Date.now();
    } catch (error) {
      notificationCount.hidden = true;
      notificationToggle.setAttribute("aria-label", "Notifications unavailable");
      notificationTotal.textContent = "—";
      notificationNearest.textContent = "—";
      notificationNearestLabel.textContent = "Couldn’t load schedule";
      notificationContent.replaceChildren();
      const errorMessage = document.createElement("p");
      errorMessage.className = "notification-error";
      errorMessage.textContent = "Expiry notifications couldn’t be loaded.";
      const retryButton = document.createElement("button");
      retryButton.className = "notification-retry";
      retryButton.type = "button";
      retryButton.textContent = "Try again";
      retryButton.addEventListener("click", loadNotifications, { once: true });
      notificationContent.append(errorMessage, retryButton);
    } finally {
      notificationPanel.setAttribute("aria-busy", "false");
      isNotificationLoading = false;
    }
  };

  notificationToggle.addEventListener("click", () => {
    const isExpanded = notificationToggle.getAttribute("aria-expanded") === "true";
    setNotificationOpen(!isExpanded);
    if (!isExpanded && Date.now() - lastNotificationLoad > 60_000) loadNotifications();
  });

  notificationClose.addEventListener("click", () => setNotificationOpen(false, true));
  notificationBackdrop.addEventListener("click", () => setNotificationOpen(false));

  document.addEventListener("click", (event) => {
    if (!notificationMenu.contains(event.target) && !notificationPanel.contains(event.target)) {
      setNotificationOpen(false);
    }
  });

  document.addEventListener("keydown", (event) => {
    if (notificationToggle.getAttribute("aria-expanded") !== "true") return;

    if (event.key === "Escape") {
      setNotificationOpen(false, true);
      return;
    }

    if (event.key === "Tab") {
      const focusableElements = notificationPanel.querySelectorAll('a[href], button:not([disabled])');
      const firstElement = focusableElements[0];
      const lastElement = focusableElements[focusableElements.length - 1];
      if (event.shiftKey && (document.activeElement === firstElement || !notificationPanel.contains(document.activeElement))) {
        event.preventDefault();
        lastElement.focus();
      } else if (!event.shiftKey && (document.activeElement === lastElement || !notificationPanel.contains(document.activeElement))) {
        event.preventDefault();
        firstElement.focus();
      }
    }
  });

  loadNotifications();
}

if (searchForm && mobileSearchToggle) {
  mobileSearchToggle.addEventListener("click", () => {
    const isExpanded = mobileSearchToggle.getAttribute("aria-expanded") === "true";
    searchForm.classList.toggle("is-expanded", !isExpanded);
    mobileSearchToggle.setAttribute("aria-expanded", String(!isExpanded));
    mobileSearchToggle.setAttribute("aria-label", isExpanded ? "Open document search" : "Close document search");
    if (!isExpanded) searchForm.querySelector("input").focus();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && searchForm.classList.contains("is-expanded")) {
      searchForm.classList.remove("is-expanded");
      mobileSearchToggle.setAttribute("aria-expanded", "false");
      mobileSearchToggle.setAttribute("aria-label", "Open document search");
    }
  });
}

if (sidebar && sidebarToggle && sidebarScrim) {
  const shell = document.querySelector(".workspace-shell");
  const isMobile = () => window.innerWidth <= 760;
  const syncSidebarToggle = () => {
    const expanded = isMobile()
      ? sidebar.classList.contains("is-open")
      : !shell.classList.contains("is-sidebar-collapsed");
    sidebarToggle.setAttribute("aria-expanded", String(expanded));
    sidebarToggle.setAttribute(
      "aria-label",
      isMobile()
        ? expanded
          ? "Close workspace menu"
          : "Open workspace menu"
        : expanded
          ? "Collapse workspace sidebar"
          : "Expand workspace sidebar",
    );
  };

  const closeSidebar = () => {
    sidebar.classList.remove("is-open");
    sidebarScrim.classList.remove("is-open");
    syncSidebarToggle();
  };

  syncSidebarToggle();
  sidebarToggle.addEventListener("click", () => {
    if (isMobile()) {
      const isOpen = sidebar.classList.contains("is-open");
      sidebar.classList.toggle("is-open", !isOpen);
      sidebarScrim.classList.toggle("is-open", !isOpen);
    } else {
      shell.classList.toggle("is-sidebar-collapsed");
    }
    syncSidebarToggle();
  });

  sidebarScrim.addEventListener("click", closeSidebar);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && isMobile()) closeSidebar();
  });
  window.addEventListener("resize", () => {
    if (isMobile()) {
      shell.classList.remove("is-sidebar-collapsed");
      closeSidebar();
    } else {
      closeSidebar();
    }
  });
}

document.querySelectorAll("[data-confirm-delete]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm("Delete this document record? This cannot be undone.")) {
      event.preventDefault();
    }
  });
});

(() => {
  const DEMO_EMAIL = "tester@example.com";
  const DEMO_PASSWORD = "demo-pass-123";
  const STORAGE_KEY = "testmate_demo_user";
  const COOKIE_NAME = "testmate_demo_session";

  const loginView = document.getElementById("login-view");
  const dashboardView = document.getElementById("dashboard-view");
  const loginForm = document.getElementById("login-form");
  const emailInput = document.getElementById("email");
  const passwordInput = document.getElementById("password");
  const loginError = document.getElementById("login-error");
  const welcomeText = document.getElementById("welcome-text");
  const logoutButton = document.getElementById("logout-button");
  const taskForm = document.getElementById("task-form");
  const environmentSelect = document.getElementById("environment");
  const alertsCheckbox = document.getElementById("enable-alerts");
  const searchInput = document.getElementById("search-input");
  const notesTextarea = document.getElementById("notes");
  const formResult = document.getElementById("form-result");
  const loadStatusButton = document.getElementById("load-status-button");
  const dynamicStatus = document.getElementById("dynamic-status");
  const hoverTarget = document.getElementById("hover-target");
  const hoverTooltip = document.getElementById("hover-tooltip");

  function setError(message) {
    if (!message) {
      loginError.textContent = "";
      loginError.hidden = true;
      return;
    }
    loginError.textContent = message;
    loginError.hidden = false;
  }

  function renderView() {
    const activeUser = window.localStorage.getItem(STORAGE_KEY);
    if (activeUser) {
      loginView.hidden = true;
      dashboardView.hidden = false;
      welcomeText.textContent = `Signed in as ${activeUser}.`;
      document.title = "TestMate Demo Dashboard";
    } else {
      loginView.hidden = false;
      dashboardView.hidden = true;
      formResult.hidden = true;
      dynamicStatus.hidden = true;
      document.title = "TestMate Demo App";
    }
  }

  loginForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const email = emailInput.value.trim();
    const password = passwordInput.value;

    if (!email || !password) {
      setError("Email and password are required.");
      return;
    }

    if (!email.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }

    if (email !== DEMO_EMAIL || password !== DEMO_PASSWORD) {
      setError("Invalid synthetic demo credentials.");
      return;
    }

    setError("");
    window.localStorage.setItem(STORAGE_KEY, email);
    document.cookie = `${COOKIE_NAME}=active; path=/; SameSite=Lax`;
    passwordInput.value = "";
    renderView();
  });

  logoutButton.addEventListener("click", () => {
    window.localStorage.removeItem(STORAGE_KEY);
    document.cookie = `${COOKIE_NAME}=; path=/; max-age=0`;
    emailInput.value = "";
    passwordInput.value = "";
    setError("");
    renderView();
  });

  taskForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const env = environmentSelect.value;
    const alerts = alertsCheckbox.checked ? "enabled" : "disabled";
    const query = searchInput.value.trim() || "none";
    const notes = notesTextarea.value.trim() ? "added" : "none";
    formResult.textContent =
      `Saved: env=${env}, alerts=${alerts}, search=${query}, notes=${notes}`;
    formResult.hidden = false;
  });

  loadStatusButton.addEventListener("click", () => {
    dynamicStatus.hidden = true;
    window.setTimeout(() => {
      dynamicStatus.hidden = false;
    }, 150);
  });

  hoverTarget.addEventListener("mouseenter", () => {
    hoverTooltip.hidden = false;
  });

  hoverTarget.addEventListener("mouseleave", () => {
    hoverTooltip.hidden = true;
  });

  renderView();
})();

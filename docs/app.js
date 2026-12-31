// Privacy-safe static demo data (100% fictional, zero API calls).
const SEGMENT_COLORS = ["#4285F4", "#34A853", "#FBBC04", "#EA4335"];

const accounts = [
  { no: 1, email: "demo.photos@example.com", role: "PHOTOS ONLY", used: 11.8, limit: 15.0 },
  { no: 2, email: "demo.college@example.com", role: "COLLEGE", used: 7.2, limit: 15.0 },
  { no: 3, email: "demo.videos@example.com", role: "VIDEOS", used: 9.4, limit: 15.0 },
  { no: 4, email: "demo.extra@example.com", role: "DOCUMENTS", used: 4.2, limit: 15.0 },
];

const scanSamples = {
  1: {
    files: 412,
    duplicates: [
      { name: "beach_sunset_copy.jpg", size: "6.4 MB", match: "MD5 x2" },
      { name: "IMG_2026_event.png", size: "4.1 MB", match: "MD5 x2" },
    ],
    large: [{ name: "raw_album_archive.zip", size: "240 MB" }],
  },
  2: {
    files: 189,
    duplicates: [{ name: "dbms_notes_final.pdf", size: "3.2 MB", match: "MD5 x3" }],
    large: [{ name: "ml_dataset_sample.csv", size: "185 MB" }],
  },
  3: {
    files: 64,
    duplicates: [],
    large: [
      { name: "project_demo_4k.mp4", size: "1.4 GB" },
      { name: "drone_clip_02.mov", size: "620 MB" },
    ],
  },
  4: {
    files: 95,
    duplicates: [{ name: "tax_receipt_2025.pdf", size: "1.1 MB", match: "Name+Size x2" }],
    large: [],
  },
};

const uploadHistory = [];

// Helper to show a spinner, disable the button (prevent double clicks), and restore cleanly.
function runWithButtonLoading(button, loadingLabel, durationMs, onComplete) {
  if (!button || button.disabled) return;
  const originalHtml = button.innerHTML;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  button.innerHTML = `<span class="btn-spinner" aria-hidden="true"></span><span>${loadingLabel}</span>`;
  setTimeout(() => {
    try {
      onComplete();
    } finally {
      button.disabled = false;
      button.removeAttribute("aria-busy");
      button.innerHTML = originalHtml;
    }
  }, durationMs);
}

function predictRole(filename) {
  const lower = (filename || "").toLowerCase();
  if (/(lecture|assignment|lab|exam|sem\d|semester|syllabus|thesis|notes|college|ppt)/.test(lower)) {
    return { role: "COLLEGE", conf: 90, reason: "Matched academic/college keyword" };
  }
  if (/(game|gaming|steam|valorant|minecraft|replay|mod)/.test(lower)) {
    return { role: "GAMING", conf: 88, reason: "Matched gaming keyword" };
  }
  if (/\.(jpg|jpeg|png|heic|webp|gif|raw)$/.test(lower)) {
    return { role: "PHOTOS ONLY", conf: 86, reason: "Matched image extension" };
  }
  if (/\.(mp4|mov|mkv|avi|webm)$/.test(lower)) {
    return { role: "VIDEOS", conf: 87, reason: "Matched video extension" };
  }
  if (/\.(pdf|doc|docx|xlsx|csv|txt)$/.test(lower)) {
    return { role: "DOCUMENTS", conf: 78, reason: "Matched document extension" };
  }
  return { role: "EXTRA", conf: 52, reason: "No strong keyword/extension match; fallback to most free space" };
}

function chooseAccount(predictedRole) {
  const token = predictedRole.split(" ")[0];
  const matched = accounts.filter((a) => a.role.includes(token) && a.limit - a.used > 0.1);
  if (matched.length > 0) {
    return matched.sort((a, b) => (b.limit - b.used) - (a.limit - a.used))[0];
  }
  return [...accounts].sort((a, b) => (b.limit - b.used) - (a.limit - a.used))[0];
}

function renderDashboard() {
  const totalLimit = accounts.reduce((s, a) => s + a.limit, 0);
  const totalUsed = accounts.reduce((s, a) => s + a.used, 0);
  const totalLeft = Math.max(totalLimit - totalUsed, 0);

  document.getElementById("summarySubtitle").textContent = `${accounts.length} Demo Accounts = ${totalLimit.toFixed(1)} GB Free Storage`;
  document.getElementById("totalLimit").textContent = `${totalLimit.toFixed(1)} GB`;
  document.getElementById("totalUsed").textContent = `${totalUsed.toFixed(1)} GB`;
  document.getElementById("totalLeft").textContent = `${totalLeft.toFixed(1)} GB`;

  const totalBar = document.getElementById("totalBar");
  totalBar.innerHTML = accounts
    .map((a, i) => `<div style="width:${(a.used / totalLimit) * 100}%;background:${SEGMENT_COLORS[i % SEGMENT_COLORS.length]}" title="Mail ${a.no}: ${a.used.toFixed(1)} GB"></div>`)
    .join("");

  const grid = document.getElementById("accountsGrid");
  grid.innerHTML = accounts
    .map((a) => {
      const left = Math.max(a.limit - a.used, 0);
      const pct = Math.round((a.used / a.limit) * 100);
      const color = pct > 85 ? "#dc2626" : pct > 60 ? "#f59e0b" : "#16a34a";
      return `
        <article class="card">
          <div class="card-top">
            <div class="icon">📁</div>
            <span class="badge">${a.role}</span>
          </div>
          <h3>Mail ${a.no}</h3>
          <p class="email">${a.email}</p>
          <p class="quota-line"><b>${a.used.toFixed(1)} GB</b> used of ${a.limit.toFixed(1)} GB</p>
          <div class="bar"><div class="fill" style="width:${pct}%;background:${color}"></div></div>
          <div class="meta-row"><span>${pct}%</span><span>${left.toFixed(1)} GB left</span></div>
          <button class="btn" type="button" onclick="openScan(${a.no}, this)">Scan &amp; Analyze (Demo)</button>
        </article>`;
    })
    .join("");

  const select = document.getElementById("targetSlot");
  select.innerHTML = `<option value="auto">Auto (Recommended by Router)</option>` +
    accounts.map((a) => `<option value="${a.no}">Mail ${a.no} — ${a.role} (${(a.limit - a.used).toFixed(1)} GB free)</option>`).join("");
}

window.openScan = function (slotNo, btnEl) {
  const showResults = () => {
    const acc = accounts.find((a) => a.no === slotNo);
    const data = scanSamples[slotNo];
    const panel = document.getElementById("scanPanel");
    panel.hidden = false;
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    document.getElementById("scanTitle").textContent = `Scan Results — Mail ${slotNo} (${acc.role})`;
    document.getElementById("scanSubtitle").textContent = `${acc.email} • ${data.files} files inspected (read-only simulation)`;

    const dupList = document.getElementById("dupList");
    dupList.innerHTML = data.duplicates.length
      ? data.duplicates.map((d) => `<div class="list-item"><span>${d.name} (${d.size})</span><span class="tag">${d.match}</span></div>`).join("")
      : `<div class="list-item"><span>No duplicate files found — clean!</span></div>`;

    const largeList = document.getElementById("largeList");
    largeList.innerHTML = data.large.length
      ? data.large.map((f) => `<div class="list-item"><span>${f.name}</span><b>${f.size}</b></div>`).join("")
      : `<div class="list-item"><span>No files over 100 MB found.</span></div>`;
  };

  if (btnEl) {
    runWithButtonLoading(btnEl, "Scanning...", 380, showResults);
  } else {
    showResults();
  }
};

function updatePrediction() {
  const filename = document.getElementById("filenameInput").value.trim();
  const box = document.getElementById("predictBox");
  if (!filename) {
    box.hidden = true;
    return;
  }
  const pred = predictRole(filename);
  const chosen = chooseAccount(pred.role);
  const free = (chosen.limit - chosen.used).toFixed(1);
  box.hidden = false;
  box.textContent = `Suggested: ${pred.role} (${pred.conf}%) -> Mail ${chosen.no} (${chosen.role}, ${free} GB free). ${pred.reason}.`;
}

document.getElementById("closeScanBtn").addEventListener("click", () => {
  document.getElementById("scanPanel").hidden = true;
});

document.getElementById("filenameInput").addEventListener("input", updatePrediction);

document.getElementById("fileInput").addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (file) {
    document.getElementById("filenameInput").value = file.name;
    updatePrediction();
  }
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    document.getElementById("filenameInput").value = chip.dataset.sample;
    updatePrediction();
  });
});

document.getElementById("uploadForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const filename = document.getElementById("filenameInput").value.trim();
  if (!filename) return;
  const submitBtn = e.target.querySelector('button[type="submit"]');

  runWithButtonLoading(submitBtn, "Uploading...", 480, () => {
    const pred = predictRole(filename);
    const override = document.getElementById("targetSlot").value;
    const target = override === "auto"
      ? chooseAccount(pred.role)
      : accounts.find((a) => String(a.no) === override) || chooseAccount(pred.role);

    uploadHistory.unshift({
      filename,
      account: `Mail ${target.no}`,
      predicted: pred.role,
      chosen: target.role,
      size: "2.4 MB (sim)",
    });

    const toast = document.getElementById("toast");
    toast.hidden = false;
    toast.textContent = `Simulated upload of "${filename}" to Mail ${target.no} (${target.role}). No data left your browser.`;

    document.getElementById("uploadsPanel").hidden = false;
    document.getElementById("uploadsBody").innerHTML = uploadHistory
      .slice(0, 6)
      .map((u) => `<tr><td>${u.filename}</td><td>${u.account}</td><td>${u.predicted}</td><td>${u.chosen}</td><td>${u.size}</td></tr>`)
      .join("");
  });
});

renderDashboard();

// --- Browser-only Login / Welcome Screen (uses localStorage, zero server calls) ---
const DEMO_USER_KEY = "ssm_demo_user";
const loginScreen = document.getElementById("loginScreen");
const appShell = document.getElementById("appShell");
const demoNameInput = document.getElementById("demoNameInput");
const loginAvatar = document.getElementById("loginAvatar");
const topUserName = document.getElementById("topUserName");
const topUserAvatar = document.getElementById("topUserAvatar");

function showDashboard(name) {
  const cleanName = (name || "Demo User").trim() || "Demo User";
  topUserName.textContent = cleanName;
  topUserAvatar.textContent = cleanName.charAt(0).toUpperCase();
  loginScreen.hidden = true;
  appShell.hidden = false;
}

function showLogin() {
  loginScreen.hidden = false;
  appShell.hidden = true;
}

demoNameInput.addEventListener("input", () => {
  const val = demoNameInput.value.trim();
  loginAvatar.textContent = val ? val.charAt(0).toUpperCase() : "D";
});

document.getElementById("loginForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const name = demoNameInput.value.trim() || "Demo User";
  const submitBtn = e.target.querySelector('button[type="submit"]');
  runWithButtonLoading(submitBtn, "Opening Demo...", 260, () => {
    try { localStorage.setItem(DEMO_USER_KEY, name); } catch (err) {}
    showDashboard(name);
  });
});

document.getElementById("skipLoginBtn").addEventListener("click", () => {
  try { localStorage.setItem(DEMO_USER_KEY, "Demo User"); } catch (err) {}
  showDashboard("Demo User");
});

document.getElementById("logoutBtn").addEventListener("click", () => {
  try { localStorage.removeItem(DEMO_USER_KEY); } catch (err) {}
  showLogin();
});

try {
  const saved = localStorage.getItem(DEMO_USER_KEY);
  if (saved) {
    showDashboard(saved);
  } else {
    showLogin();
  }
} catch (err) {
  showLogin();
}

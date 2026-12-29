(() => {
  const COLORS = {
    ink: "#1F2421",
    terracotta: "#A64B2A",
    forest: "#2B5441",
    ochre: "#B07A2E",
    slate: "#647078",
    muted: "#8B918D",
    grid: "#E4DFD4",
  };

  Chart.defaults.font.family = '"Source Sans 3", -apple-system, BlinkMacSystemFont, sans-serif';
  Chart.defaults.color = "#4A504C";

  const fmtInt = (n) => new Intl.NumberFormat("en-US").format(Math.round(n || 0));
  const fmtBRL = (n) => `R$ ${new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 }).format(n || 0)}`;
  const fmtM = (n) => `R$ ${(Number(n || 0) / 1e6).toFixed(2)}M`;
  const niceCat = (s) => String(s || "uncategorized").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

  let DATA = null;
  let charts = {};
  let catSort = { key: "gmv", dir: -1 };

  async function init() {
    const res = await fetch("./data/summary_metrics.json");
    if (!res.ok) throw new Error(`Failed to load summary_metrics.json (${res.status})`);
    DATA = await res.json();

    populateKPIs();
    renderMonthly("gmv");
    renderDelayChart();
    renderGeoChart("regions");
    renderCohortTable();
    renderRFM("revenue_share_pct");
    renderCategoryChart("gmv");
    renderCategoryTable();
    renderInstallmentChart();
    renderLorenzChart();
    renderReconciliation();
    bindEvents();
  }

  function populateKPIs() {
    const k = DATA.kpis;
    document.getElementById("kpi-gmv").textContent = fmtM(k.gross_gmv);
    document.getElementById("kpi-orders").textContent = fmtInt(k.completed_orders);
    document.getElementById("kpi-orders-sub").textContent = `of ${fmtInt(k.total_orders)} total`;
    document.getElementById("kpi-buyers").textContent = fmtInt(k.unique_buyers);
    document.getElementById("kpi-repeat").textContent = `${k.repeat_buyer_rate_pct.toFixed(2)}%`;
    document.getElementById("kpi-repeat-sub").textContent = `${fmtInt(k.repeat_buyers)} repeat buyers`;
    document.getElementById("kpi-freight").textContent = `${k.freight_share_pct.toFixed(2)}%`;
    document.getElementById("kpi-aov-sub").textContent = `AOV ${fmtBRL(k.aov_gross)}`;
    document.getElementById("kpi-ontime").textContent = `${k.on_time_rate_pct.toFixed(2)}%`;
    document.getElementById("kpi-days-sub").textContent = `Avg ${k.avg_delivery_days.toFixed(1)} days`;
    document.getElementById("yoy-gmv-text").textContent = `+${k.yoy_gmv_growth_pct.toFixed(1)}%`;
    document.getElementById("yoy-orders-text").textContent = `+${k.yoy_orders_growth_pct.toFixed(1)}%`;
    document.getElementById("top10-share").textContent = DATA.sellers.top_10_pct_revenue_share.toFixed(1);
    document.getElementById("top20-share").textContent = DATA.sellers.top_20_pct_revenue_share.toFixed(1);
  }

  function renderMonthly(mode) {
    const ctx = document.getElementById("monthlyChart");
    if (charts.monthly) charts.monthly.destroy();

    const rows = DATA.monthly;
    const labels = rows.map((r) => r.purchase_month + (r.is_partial ? "*" : ""));

    let datasets = [];
    if (mode === "gmv") {
      datasets = [{
        label: "Gross GMV (R$)",
        data: rows.map((r) => r.gmv),
        backgroundColor: rows.map((r) => (r.is_partial ? "#CFCAC0" : COLORS.forest)),
        borderWidth: 0,
      }];
    } else if (mode === "orders") {
      datasets = [{
        label: "Total Orders",
        data: rows.map((r) => r.orders),
        backgroundColor: rows.map((r) => (r.is_partial ? "#CFCAC0" : COLORS.ink)),
        borderWidth: 0,
      }];
    } else {
      datasets = [
        {
          label: "Product Revenue (R$)",
          data: rows.map((r) => r.product_revenue),
          backgroundColor: COLORS.forest,
        },
        {
          label: "Freight Value (R$)",
          data: rows.map((r) => r.freight_value),
          backgroundColor: COLORS.ochre,
        },
      ];
    }

    charts.monthly = new Chart(ctx, {
      type: "bar",
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { stacked: mode === "split", grid: { display: false } },
          y: {
            stacked: mode === "split",
            grid: { color: COLORS.grid },
            ticks: {
              callback: (v) => (mode === "orders" ? fmtInt(v) : `R$${(v / 1000).toFixed(0)}k`),
            },
          },
        },
        plugins: {
          legend: { display: mode === "split", position: "top", align: "start" },
          tooltip: {
            callbacks: {
              label: (c) => `${c.dataset.label}: ${mode === "orders" ? fmtInt(c.raw) : fmtBRL(c.raw)}`,
            },
          },
        },
      },
    });
  }

  function renderDelayChart() {
    const rows = DATA.delivery_buckets;
    charts.delay = new Chart(document.getElementById("delayChart"), {
      type: "bar",
      data: {
        labels: rows.map((r) => r.delay_bucket),
        datasets: [
          {
            label: "% 1–2 Star Reviews",
            data: rows.map((r) => r.pct_1_2_star),
            backgroundColor: rows.map((r, i) => (i <= 1 ? COLORS.forest : COLORS.terracotta)),
            yAxisID: "y1",
          },
          {
            type: "line",
            label: "Avg Review Score (1–5)",
            data: rows.map((r) => r.avg_review_score),
            borderColor: COLORS.ink,
            backgroundColor: COLORS.ink,
            borderWidth: 2,
            pointRadius: 4,
            yAxisID: "y",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { grid: { display: false } },
          y: {
            position: "left",
            min: 1,
            max: 5,
            grid: { color: COLORS.grid },
            title: { display: true, text: "Avg Score" },
          },
          y1: {
            position: "right",
            min: 0,
            max: 100,
            grid: { drawOnChartArea: false },
            title: { display: true, text: "% 1–2 Star" },
            ticks: { callback: (v) => `${v}%` },
          },
        },
        plugins: { legend: { position: "top", align: "start" } },
      },
    });
  }

  function renderGeoChart(mode) {
    const ctx = document.getElementById("geoChart");
    if (charts.geo) charts.geo.destroy();

    const rows = mode === "regions"
      ? [...DATA.regions]
      : [...DATA.states].sort((a, b) => b.late_rate_pct - a.late_rate_pct).slice(0, 10);
    const labels = rows.map((r) => (mode === "regions" ? r.macro_region : r.customer_state));

    charts.geo = new Chart(ctx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Late-Delivery %",
            data: rows.map((r) => r.late_rate_pct),
            backgroundColor: COLORS.terracotta,
          },
          {
            label: "Freight / Price %",
            data: rows.map((r) => r.freight_to_price_pct),
            backgroundColor: COLORS.ochre,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { grid: { display: false } },
          y: { grid: { color: COLORS.grid }, ticks: { callback: (v) => `${v}%` } },
        },
        plugins: { legend: { position: "top", align: "start" } },
      },
    });
  }

  function renderCohortTable() {
    const tbody = document.getElementById("cohort-tbody");
    tbody.innerHTML = DATA.cohorts.map((row) => {
      const cells = row.retention_pct.map((val, idx) => {
        if (val === null || val === undefined) return `<td class="heat"></td>`;
        if (idx === 0) {
          return `<td class="heat" style="background:#2B5441;color:#F8F6F1;font-weight:600;">100%</td>`;
        }
        const alpha = Math.min(0.9, Math.max(0.06, val / 2.2));
        const bg = `rgba(166, 75, 42, ${alpha.toFixed(2)})`;
        const fg = alpha > 0.48 ? "#F8F6F1" : "#1F2421";
        return `<td class="heat" style="background:${bg};color:${fg};" title="${row.cohort_month} M+${idx}: ${row.active_buyers[idx]} buyers">${val.toFixed(2)}%</td>`;
      }).join("");
      return `<tr><td><strong>${row.cohort_month}</strong></td><td class="num">${fmtInt(row.cohort_size)}</td>${cells}</tr>`;
    }).join("");
  }

  function renderRFM(field) {
    const ctx = document.getElementById("rfmChart");
    if (charts.rfm) charts.rfm.destroy();

    const rows = DATA.rfm;
    const palette = [COLORS.forest, "#4A7C64", COLORS.slate, COLORS.ochre, COLORS.terracotta];
    charts.rfm = new Chart(ctx, {
      type: "bar",
      data: {
        labels: rows.map((r) => r.segment),
        datasets: [{
          label: field === "revenue_share_pct" ? "Revenue Share %" : "Customer Share %",
          data: rows.map((r) => r[field]),
          backgroundColor: palette,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { grid: { color: COLORS.grid }, ticks: { callback: (v) => `${v}%` }, max: 80 },
          y: { grid: { display: false } },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (c) => {
                const r = rows[c.dataIndex];
                return `${c.raw.toFixed(2)}% (${fmtInt(r.customers)} buyers · ${fmtM(r.revenue)})`;
              },
            },
          },
        },
      },
    });
  }

  function renderCategoryChart(metric) {
    const ctx = document.getElementById("categoryChart");
    if (charts.cat) charts.cat.destroy();

    const rows = [...DATA.categories].sort((a, b) => (b[metric] || 0) - (a[metric] || 0));
    const colorMap = {
      gmv: COLORS.forest,
      freight_to_price_pct: COLORS.ochre,
      avg_review_score: COLORS.slate,
    };
    charts.cat = new Chart(ctx, {
      type: "bar",
      data: {
        labels: rows.map((r) => niceCat(r.category_en)),
        datasets: [{
          data: rows.map((r) => r[metric]),
          backgroundColor: colorMap[metric],
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            grid: { color: COLORS.grid },
            min: metric === "avg_review_score" ? 3.5 : 0,
            ticks: {
              callback: (v) => {
                if (metric === "gmv") return `R$${(v / 1000).toFixed(0)}k`;
                if (metric === "freight_to_price_pct") return `${v}%`;
                return v.toFixed(1);
              },
            },
          },
          y: { grid: { display: false } },
        },
        plugins: { legend: { display: false } },
      },
    });
  }

  function renderCategoryTable(filterText = "") {
    const q = filterText.trim().toLowerCase();
    const rows = DATA.categories
      .filter((r) => !q || niceCat(r.category_en).toLowerCase().includes(q))
      .sort((a, b) => {
        const av = a[catSort.key];
        const bv = b[catSort.key];
        if (typeof av === "string") return av.localeCompare(bv) * catSort.dir;
        return ((av || 0) - (bv || 0)) * catSort.dir;
      });

    document.getElementById("category-tbody").innerHTML = rows.map((r) => `
      <tr>
        <td><strong>${niceCat(r.category_en)}</strong></td>
        <td class="num">${fmtInt(r.orders)}</td>
        <td class="num">${fmtBRL(r.gmv)}</td>
        <td class="num">${fmtBRL(r.aov)}</td>
        <td class="num">${r.freight_to_price_pct.toFixed(1)}%</td>
        <td class="num">${r.avg_review_score.toFixed(2)}</td>
      </tr>
    `).join("");
  }

  function renderInstallmentChart() {
    const rows = DATA.installments;
    charts.inst = new Chart(document.getElementById("installmentChart"), {
      type: "bar",
      data: {
        labels: rows.map((r) => r.installment_bucket),
        datasets: [
          {
            label: "Share of Credit-Card Txns (%)",
            data: rows.map((r) => r.share_pct),
            backgroundColor: COLORS.slate,
            yAxisID: "y",
          },
          {
            type: "line",
            label: "Avg Order Value (R$)",
            data: rows.map((r) => r.avg_order_value),
            borderColor: COLORS.terracotta,
            backgroundColor: COLORS.terracotta,
            borderWidth: 2,
            yAxisID: "y1",
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { grid: { display: false } },
          y: { position: "left", grid: { color: COLORS.grid }, ticks: { callback: (v) => `${v}%` } },
          y1: { position: "right", grid: { drawOnChartArea: false }, ticks: { callback: (v) => `R$${v}` } },
        },
        plugins: { legend: { position: "top", align: "start" } },
      },
    });
  }

  function renderLorenzChart() {
    const pts = DATA.sellers.lorenz;
    charts.lorenz = new Chart(document.getElementById("lorenzChart"), {
      type: "line",
      data: {
        labels: pts.map((p) => `${p.seller_pct}%`),
        datasets: [
          {
            label: "Actual Cumulative Revenue %",
            data: pts.map((p) => p.revenue_pct),
            borderColor: COLORS.forest,
            backgroundColor: "rgba(43, 84, 65, 0.12)",
            fill: true,
            tension: 0.2,
          },
          {
            label: "Perfect Equality",
            data: pts.map((p) => p.seller_pct),
            borderColor: COLORS.muted,
            borderDash: [5, 5],
            borderWidth: 1.5,
            pointRadius: 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: { title: { display: true, text: "Cumulative % of Sellers" }, grid: { display: false } },
          y: { title: { display: true, text: "Cumulative % of Revenue" }, grid: { color: COLORS.grid }, max: 100 },
        },
        plugins: { legend: { position: "top", align: "start" } },
      },
    });
  }

  function renderReconciliation() {
    const h = DATA.hygiene;
    const items = [
      { label: "Total Orders (Denominator)", val: fmtInt(h.raw_counts.orders) },
      { label: "Orphaned Orders (no items)", val: fmtInt(h.orphaned_orders) },
      { label: "Orders w/ >1 Payment Row", val: fmtInt(h.orders_with_multiple_payments) },
      { label: "Duplicate Review Rows Collapsed", val: fmtInt(h.duplicate_review_rows_collapsed) },
    ];
    document.getElementById("reconciliation-grid").innerHTML = items.map((it) => `
      <div class="recon-item">
        <div class="recon-label">${it.label}</div>
        <div class="recon-val">${it.val}</div>
      </div>
    `).join("");
  }

  function bindEvents() {
    document.querySelectorAll("[data-monthly]").forEach((btn) => {
      btn.addEventListener("click", () => {
        btn.parentElement.querySelectorAll(".toggle-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderMonthly(btn.dataset.monthly);
      });
    });

    document.querySelectorAll("[data-geo]").forEach((btn) => {
      btn.addEventListener("click", () => {
        btn.parentElement.querySelectorAll(".toggle-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderGeoChart(btn.dataset.geo);
      });
    });

    document.querySelectorAll("[data-rfm]").forEach((btn) => {
      btn.addEventListener("click", () => {
        btn.parentElement.querySelectorAll(".toggle-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderRFM(btn.dataset.rfm);
      });
    });

    document.querySelectorAll("[data-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        btn.parentElement.querySelectorAll(".toggle-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderCategoryChart(btn.dataset.cat);
      });
    });

    document.getElementById("cat-search").addEventListener("input", (e) => {
      renderCategoryTable(e.target.value);
    });

    document.querySelectorAll("#category-table th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const key = th.dataset.sort;
        if (catSort.key === key) catSort.dir *= -1;
        else catSort = { key, dir: key === "category_en" ? 1 : -1 };
        renderCategoryTable(document.getElementById("cat-search").value);
      });
    });

    document.querySelectorAll(".copy-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const text = document.getElementById(btn.dataset.copyTarget).innerText;
        await navigator.clipboard.writeText(text);
        const orig = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => { btn.textContent = orig; }, 1400);
      });
    });
  }

  init().catch((err) => {
    console.error("Olist app init error:", err);
  });
})();

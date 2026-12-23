/*
=============================================
Statistics tab
=============================================
*/

// the order is the stacking order of the chart, bottom first
const STAT_TIMES = [
    ["gathering_time", "Gathering"],
    ["converting_time", "Converting"],
    ["misc_time", "Collecting and planters"],
    ["bug_run_time", "Bug runs and bosses"],
]
const STAT_COUNTS = [
    ["bosses", "Boss kills"],
    ["vicious_bees", "Vicious Bee kills"],
    ["bug_fights_won", "Bug fights won"],
    ["quests_completed", "Quests done"],
    ["planter_harvests", "Planters harvested"],
    ["disconnects", "Disconnects"],
]
const STAT_KEYS = [...STAT_TIMES, ...STAT_COUNTS].map(([key]) => key)

let statsData = null
let statsRange = localStorage.getItem("statisticsRange") || "week"
let statsShown = ""

// days are handled as UTC midnights, so daylight saving can't shift them
const statsDate = (day) => new Date(`${day}T00:00:00Z`)
const statsDayKey = (date) => date.toISOString().slice(0, 10)
const statsDayLabel = (day, options = { month: "short", day: "numeric" }) =>
    statsDate(day).toLocaleDateString(undefined, { ...options, timeZone: "UTC" })

function statsDaysBefore(day, count) {
    const date = statsDate(day)
    date.setUTCDate(date.getUTCDate() - count)
    return statsDayKey(date)
}

function statsDuration(seconds) {
    const total = Math.round(seconds || 0)
    if (total < 60) return `${total}s`
    const minutes = Math.floor(total / 60)
    if (minutes < 60) return `${minutes}m`
    return `${Math.floor(minutes / 60).toLocaleString()}h ${String(minutes % 60).padStart(2, "0")}m`
}

function statsSum(list) {
    const totals = Object.fromEntries(STAT_KEYS.map((key) => [key, 0]))
    for (const item of list) {
        for (const key of STAT_KEYS) totals[key] += item?.[key] || 0
    }
    return totals
}

const statsActive = (totals) => STAT_TIMES.reduce((sum, [key]) => sum + totals[key], 0)
const statsHasAny = (totals) => STAT_KEYS.some((key) => totals[key] > 0)

// Totals, chart columns and daily rows for one range
function statsView(data, range) {
    const today = data.today
    if (range === "session") {
        return { totals: statsSum([data.session.totals]), columns: [], days: [] }
    }
    const recorded = Object.keys(data.days).sort()
    const count = { today: 1, week: 7, month: 30 }[range]
    const first = count ? statsDaysBefore(today, count - 1) : recorded[0] || today
    const inRange = count ? recorded.filter((day) => day >= first && day <= today) : recorded
    const totals = statsSum([...inRange.map((day) => data.days[day]), count ? null : data.older])

    let columns = []
    if (range !== "today") {
        // long histories are charted by month so the columns stay readable
        const byMonth = !count && statsDate(today) - statsDate(first) > 60 * 86400000
        const buckets = new Map()
        for (let date = statsDate(first); statsDayKey(date) <= today; date.setUTCDate(date.getUTCDate() + 1)) {
            const day = statsDayKey(date)
            const key = byMonth ? day.slice(0, 7) : day
            if (!buckets.has(key)) buckets.set(key, [])
            buckets.get(key).push(data.days[day])
        }
        columns = [...buckets].map(([key, days]) => ({
            label: byMonth
                ? statsDayLabel(`${key}-01`, { month: "short", year: "numeric" })
                : statsDayLabel(key, { weekday: "short", month: "short", day: "numeric" }),
            end: byMonth ? statsDayLabel(`${key}-01`, { month: "short", year: "numeric" }) : statsDayLabel(key),
            totals: statsSum(days),
        }))
    }
    return { totals, columns, days: inRange.slice().reverse() }
}

function statsElement(tag, className, text) {
    const element = document.createElement(tag)
    if (className) element.className = className
    if (text !== undefined) element.textContent = text
    return element
}

function statsSwatch(key) {
    const swatch = statsElement("i", "stats-swatch")
    swatch.dataset.stat = key
    return swatch
}

function statsSegment(key, value) {
    const segment = statsElement("span")
    segment.dataset.stat = key
    segment.style.flexGrow = value
    return segment
}

function renderStatsChart(columns) {
    const block = document.getElementById("stats-chart-block")
    const max = Math.max(0, ...columns.map((column) => statsActive(column.totals)))
    block.classList.toggle("d-none", !max)
    if (!max) return

    // the top gridline is the next round number of minutes or hours
    const steps = [60, 300, 600, 1800, 3600, 7200, 14400, 28800, 43200, 86400]
    const top = steps.find((step) => step >= max) || Math.ceil(max / 86400) * 86400
    const axis = block.querySelector(".stats-axis")
    axis.replaceChildren(...[top, top / 2, 0].map((value) => statsElement("span", "", value ? statsDuration(value).replace(/ 00m$/, "") : "0")))

    const tip = block.querySelector(".stats-tip")
    const hide = () => tip.classList.add("d-none")
    hide()
    block.querySelector(".stats-columns").replaceChildren(...columns.map((column) => {
        const active = statsActive(column.totals)
        const button = statsElement("button", "stats-column")
        button.type = "button"
        const lines = [
            ...STAT_TIMES.filter(([key]) => column.totals[key]).map(([key, label]) => [key, label, statsDuration(column.totals[key])]),
            ...STAT_COUNTS.filter(([key]) => column.totals[key]).map(([key, label]) => ["", label, column.totals[key].toLocaleString()]),
        ]
        button.setAttribute("aria-label", `${column.label}: ${lines.map(([, label, value]) => `${label} ${value}`).join(", ") || "nothing recorded"}`)

        const stack = statsElement("span", "stats-stack")
        stack.style.height = `${(active / top) * 100}%`
        stack.append(...STAT_TIMES.filter(([key]) => column.totals[key]).map(([key]) => statsSegment(key, column.totals[key])))
        button.append(stack)

        const show = () => {
            const rows = lines.map(([key, label, value]) => {
                const row = statsElement("div")
                row.append(key ? statsSwatch(key) : statsElement("i"), statsElement("span", "", label), statsElement("b", "", value))
                return row
            })
            tip.replaceChildren(statsElement("strong", "", column.label), ...(rows.length ? rows : [statsElement("div", "", "Nothing recorded")]))
            tip.classList.remove("d-none")
            const chart = tip.parentElement
            const middle = button.offsetLeft + button.parentElement.offsetLeft + button.offsetWidth / 2
            tip.style.left = `${Math.max(0, Math.min(chart.clientWidth - tip.offsetWidth, middle - tip.offsetWidth / 2))}px`
        }
        button.addEventListener("pointerenter", show)
        button.addEventListener("focus", show)
        button.addEventListener("pointerleave", hide)
        button.addEventListener("blur", hide)
        return button
    }))

    const ends = block.querySelectorAll(".stats-chart-ends span")
    ends[0].textContent = columns[0].end
    ends[1].textContent = columns.length > 1 ? columns[columns.length - 1].end : ""
}

function renderStatsDays(days) {
    const details = document.getElementById("stats-days")
    details.classList.toggle("d-none", !days.length)
    const headings = ["Day", ...STAT_TIMES.map(([, label]) => label), ...STAT_COUNTS.map(([, label]) => label)]
    const head = statsElement("tr")
    head.append(...headings.map((text) => statsElement("th", "", text)))
    const rows = days.map((day) => {
        const totals = statsSum([statsData.days[day]])
        const row = statsElement("tr")
        row.append(
            statsElement("th", "", statsDayLabel(day, { year: "numeric", month: "short", day: "numeric" })),
            ...STAT_TIMES.map(([key]) => statsElement("td", "", statsDuration(totals[key]))),
            ...STAT_COUNTS.map(([key]) => statsElement("td", "", totals[key].toLocaleString())),
        )
        return row
    })
    details.querySelector("table").replaceChildren(head, ...rows)
}

function statsEmptyMessage(data, view) {
    if (data.newer) return "These statistics were saved by a newer version of the macro. Update to see them."
    if (data.unreadable) return "The statistics file couldn't be read. Close anything that has it open, then come back to this tab."
    if (statsHasAny(view.totals)) return ""
    if (!Object.keys(data.days).length && !statsHasAny(statsSum([data.older]))) {
        return "Nothing recorded yet. Start the macro and totals appear here as it works. Runs from before this page was added aren't included."
    }
    return {
        session: "Nothing recorded in this session yet.",
        today: "Nothing recorded today.",
        week: "Nothing recorded in the last 7 days.",
        month: "Nothing recorded in the last 30 days.",
    }[statsRange] || "Nothing recorded."
}

function statsSince(data) {
    if (statsRange === "session") {
        if (!data.session.started) return ""
        return `Started ${new Date(data.session.started * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}`
    }
    const first = Object.keys(data.days).sort()[0]
    // once old days are folded together their first date is gone
    if (statsRange !== "lifetime" || !first || statsHasAny(statsSum([data.older]))) return ""
    return `Since ${statsDayLabel(first, { year: "numeric", month: "short", day: "numeric" })}`
}

function renderStatistics() {
    const empty = document.getElementById("stats-empty")
    if (!empty || !statsData) return
    for (const button of document.querySelectorAll(".stats-ranges button")) {
        button.setAttribute("aria-pressed", button.dataset.range === statsRange)
    }
    const view = statsView(statsData, statsRange)
    const message = statsEmptyMessage(statsData, view)
    empty.textContent = message
    empty.classList.toggle("d-none", !message)
    document.getElementById("stats-body").classList.toggle("d-none", !!message)
    document.getElementById("stats-since").textContent = statsSince(statsData)
    if (message) return

    const active = statsActive(view.totals)
    document.getElementById("stats-active").textContent = statsDuration(active)
    document.getElementById("stats-split").replaceChildren(
        ...STAT_TIMES.filter(([key]) => view.totals[key]).map(([key]) => statsSegment(key, view.totals[key])))
    document.getElementById("stats-times").replaceChildren(...STAT_TIMES.map(([key, label]) => {
        const row = statsElement("div")
        const term = statsElement("dt")
        term.append(statsSwatch(key), label)
        const share = active ? Math.round((view.totals[key] / active) * 100) : 0
        row.append(term, statsElement("dd", "", statsDuration(view.totals[key])), statsElement("dd", "stats-share", `${share}%`))
        return row
    }))
    document.getElementById("stats-counts").replaceChildren(...STAT_COUNTS.map(([key, label]) => {
        const item = statsElement("div")
        item.append(statsElement("dt", "", label), statsElement("dd", "", view.totals[key].toLocaleString()))
        return item
    }))
    renderStatsChart(view.columns)
    renderStatsDays(view.days)
}

const statsVisible = () => document.getElementById("statistics-placeholder").style.display === "flex"

async function loadStatistics() {
    const data = await eel.getStatistics()()
    const text = JSON.stringify(data)
    statsData = data
    // unchanged numbers are left alone, so a tooltip or a focused column survives the refresh
    // nothing is marked as shown until the page's HTML is there to draw on
    if (text === statsShown || !document.getElementById("stats-empty")) return
    statsShown = text
    renderStatistics()
}

$("#statistics-placeholder")
    .load("../htmlImports/tabs/statistics.html", () => { if (statsVisible()) loadStatistics() })
    .on("click", ".stats-ranges button", (event) => {
        statsRange = event.currentTarget.dataset.range
        localStorage.setItem("statisticsRange", statsRange)
        renderStatistics()
    })
$("#tabs-placeholder").on("click", "#statistics-tab", () => {
    statsShown = ""
    loadStatistics()
})
// the macro writes every few seconds; only look while the page is on screen
setInterval(() => { if (statsVisible() && !document.hidden) loadStatistics() }, 10000)

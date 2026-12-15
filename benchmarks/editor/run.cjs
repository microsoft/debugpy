// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License. See LICENSE in the project root.

// Keep the measurement on the renderer's monotonic clock and wait for the real
// Call Stack row to become visible, not merely for an extension-host DAP event.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const fs = require("node:fs/promises");
const path = require("node:path");
const { setTimeout: sleep } = require("node:timers/promises");
const { chromium } = require("playwright");
const { downloadAndUnzipVSCode } = require("@vscode/test-electron");

const VERSION = "1.106.3";
const START_BUTTON = ".start-debug-action-item .codicon-debug-start";
const STEP_BUTTON = ".debug-toolbar .codicon-debug-step-over";
const CONTINUE_BUTTON = ".debug-toolbar .codicon-debug-continue";
const wait = 30_000;
const [python, root, directory, output] = process.argv.slice(2);
const fixture = path.join(directory, "session_app.py");
const state = path.join(directory, "dap.json");
const report = { vscode: VERSION, status: "failed" };

function startEditor(executablePath, args, env) {
    // Playwright's Electron launcher detaches on POSIX. Spawn in the owned
    // session instead, and attach automation to the ephemeral loopback port.
    const process = spawn(executablePath, args, {
        env, detached: false, stdio: ["ignore", "ignore", "pipe"]
    });
    const exited = new Promise((resolve, reject) => {
        process.once("error", reject);
        process.once("exit", (code, signal) => resolve({ code, signal }));
    });
    const endpoint = new Promise((resolve, reject) => {
        let pending = "";
        let found = false;
        const timer = setTimeout(() => reject(new Error("No VS Code renderer endpoint")), wait);
        process.stderr.setEncoding("utf8").on("data", (chunk) => {
            global.process.stderr.write(chunk);
            if (found) return;
            pending = (pending + chunk).slice(-4096);
            const match = /DevTools listening on (ws:\/\/127\.0\.0\.1:\d+\/\S+)\r?\n/.exec(pending);
            if (match) {
                found = true;
                clearTimeout(timer);
                resolve(match[1]);
            }
        });
        exited.then(
            (status) => reject(new Error("VS Code exited before opening a renderer: " + JSON.stringify(status))),
            reject
        ).then(() => clearTimeout(timer));
    });
    return { process, endpoint, exited };
}

async function clickToStack(window, button, line) {
    await window.evaluate(({ button, line }) => {
        window.__benchRender = new Promise((resolve, reject) => {
            let frame;
            const timeout = setTimeout(() => {
                window.removeEventListener("click", start, true);
                cancelAnimationFrame(frame);
                reject(new Error(`Timed out waiting for visible stack at line ${line}`));
            }, 25_000);
            const start = (event) => {
                if (!(event.target instanceof Element) || !event.target.closest(button)) return;
                window.removeEventListener("click", start, true);
                const at = performance.now();
                const check = () => {
                    const row = Array.from(document.querySelectorAll(".stack-frame")).find((el) => {
                        const { x, y, width, height } = el.getBoundingClientRect();
                        const hit = document.elementFromPoint(x + width / 2, y + height / 2);
                        return hit && el.contains(hit) &&
                            el.querySelector(".label.expression")?.textContent === "transform" &&
                            el.querySelector(".file-name")?.textContent === "session_app.py" &&
                            el.querySelector(".line-number")?.textContent.split(":")[0] === String(line);
                    });
                    if (!row) {
                        frame = requestAnimationFrame(check);
                        return;
                    }
                    clearTimeout(timeout);
                    resolve(Math.round((performance.now() - at) * 1e6));
                };
                frame = requestAnimationFrame(check);
            };
            window.addEventListener("click", start, true);
        });
        window.__benchRender.catch(() => {});
    }, { button, line });
    await window.locator(button).click();
    return window.evaluate(() => window.__benchRender);
}

async function readState() {
    const deadline = Date.now() + wait;
    while (Date.now() < deadline) {
        try {
            const result = JSON.parse(await fs.readFile(state, "utf8"));
            if (result.terminated || result.error) return result;
        } catch (error) {
            if (error.code !== "ENOENT" && !(error instanceof SyntaxError)) throw error;
        }
        await sleep(20);
    }
    throw new Error("IDE session did not terminate");
}

async function run() {
    const settings = path.join(directory, ".vscode");
    await fs.mkdir(settings);
    const text = await fs.readFile(fixture, "utf8");
    const line = (tag) => {
        const index = text.split(/\r?\n/).findIndex((value) => value.endsWith("# perf:" + tag));
        assert.ok(index >= 0);
        return index + 1;
    };
    await fs.writeFile(path.join(settings, "launch.json"), JSON.stringify({
        version: "0.2.0",
        configurations: [{
            type: "benchmark-python", name: "Debugger performance", request: "launch",
            program: fixture, python: [python, "-Xfrozen_modules=off"], args: ["1", "3", "16"],
            cwd: directory, console: "internalConsole", redirectOutput: true, subProcess: false
        }]
    }));
    await fs.writeFile(path.join(settings, "settings.json"), JSON.stringify({
        "workbench.startupEditor": "none",
        "workbench.activityBar.location": "default",
        "security.workspace.trust.enabled": false,
        "telemetry.telemetryLevel": "off",
        "update.mode": "none",
        "extensions.autoUpdate": false,
        "window.restoreWindows": "none",
        "debug.allowBreakpointsEverywhere": true,
        "debug.internalConsoleOptions": "neverOpen"
    }));
    const executablePath = await downloadAndUnzipVSCode({
        version: VERSION, cachePath: process.env.BENCH_EDITOR_CACHE
    });
    const editor = startEditor(executablePath, [
        "--no-sandbox", "--disable-gpu", "--disable-crash-reporter", "--disable-breakpad",
        "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
        "--skip-welcome", "--skip-release-notes", "--new-window",
        "--locale=en", "--disable-workspace-trust", "--disable-telemetry",
        "--user-data-dir=" + path.join(directory, "profile"),
        "--extensions-dir=" + path.join(directory, "extensions"),
        "--extensionDevelopmentPath=" + __dirname, directory
    ], {
        ...process.env, BENCH_EDITOR_PYTHON: python, BENCH_EDITOR_PACKAGE: root,
        BENCH_EDITOR_STATE: state, BENCH_EDITOR_BREAKPOINT: String(line("stop"))
    });
    let browser;
    try {
        browser = await chromium.connectOverCDP(await editor.endpoint, { timeout: wait });
        const [context] = browser.contexts();
        const deadline = Date.now() + wait;
        let window;
        while (!(window = context.pages().find((page) => page.url().startsWith("vscode-file:")))) {
            if (Date.now() >= deadline) throw new Error("No VS Code workbench page");
            await sleep(20);
        }
        window.setDefaultTimeout(wait);
        await window.locator(".monaco-workbench").waitFor();
        await window.keyboard.press("Control+Shift+d");
        await window.locator(".start-debug-action-item .configuration").waitFor();
        report.actions_ns = {};
        report.actions_ns.launch_to_visible_stack = await clickToStack(window, START_BUTTON, line("stop"));
        report.actions_ns.step_to_visible_stack = await clickToStack(window, STEP_BUTTON, line("call"));
        await fs.writeFile(path.join(directory, "release"), "");
        await window.locator(CONTINUE_BUTTON).click();
        report.evidence = await readState();
        const { runtime, stops, exited, error, dapTerminated } = report.evidence;
        assert.equal(error, undefined);
        assert.equal(dapTerminated, true);
        assert.deepEqual(stops, ["breakpoint", "step"]);
        assert.equal(exited, 0);
        const parsed = runtime.split(/\r?\n/).filter((value) => value.startsWith("DEBUGPY_SESSION:"))
            .map((value) => JSON.parse(value.slice("DEBUGPY_SESSION:".length)));
        const [identity, , result] = parsed;
        assert.deepEqual(parsed.map((value) => value.kind), ["runtime", "idle", "result"]);
        assert.equal(path.resolve(identity.python), path.resolve(python));
        assert.equal(await fs.realpath(identity.debugger[0]),
            await fs.realpath(path.join(root, "debugpy", "__init__.py")));
        assert.equal(result.checksum, 20);
        assert.equal(result.rounds, 1);
        report.runtime = identity;
        report.gil_enabled_at_exit = result.gil_enabled;
        try {
            await window.keyboard.press("Control+Shift+w");
        } catch (error) {
            if (browser.isConnected() && !window.isClosed()) throw error;
        }
        const exit = await Promise.race([editor.exited, sleep(wait, null, { ref: false })]);
        assert.deepEqual(exit, { code: 0, signal: null }, "VS Code did not quit cleanly");
    } finally {
        if (editor.process.exitCode === null && editor.process.signalCode === null) {
            editor.process.kill("SIGTERM");
            await Promise.race([editor.exited, sleep(3000, null, { ref: false })]);
        }
        await browser?.close();
    }
    report.status = "passed";
}

run().catch((error) => {
    report.failure = String(error.stack || error);
    process.exitCode = 1;
}).finally(() => fs.writeFile(output, JSON.stringify(report, null, 2) + "\n"));

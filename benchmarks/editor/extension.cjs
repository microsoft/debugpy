// Copyright (c) Microsoft Corporation. All rights reserved.
// Licensed under the MIT License. See LICENSE in the project root.

const vscode = require("vscode");
const { writeFileSync } = require("node:fs");
const path = require("node:path");

exports.activate = (context) => {
    const root = process.env.BENCH_EDITOR_PACKAGE;
    const python = process.env.BENCH_EDITOR_PYTHON;
    const state = process.env.BENCH_EDITOR_STATE;
    const output = { runtime: "", stops: [], exited: null };
    const publish = () => writeFileSync(state, JSON.stringify(output));
    const env = Object.fromEntries(Object.entries(process.env).filter(
        ([key]) => !/^(DEBUGPY|PYDEVD|PYTHON)/i.test(key)
    ));
    Object.assign(env, {
        PYTHONPATH: root, PYTHONNOUSERSITE: "1", PYTHONDONTWRITEBYTECODE: "1",
        PYTHONHASHSEED: "0", PYTHONIOENCODING: "utf-8"
    });
    context.subscriptions.push(
        vscode.debug.registerDebugAdapterDescriptorFactory("benchmark-python", {
            createDebugAdapterDescriptor: (session) => new vscode.DebugAdapterExecutable(
                python, ["-s", "-u", "-Xfrozen_modules=off", "-m", "debugpy.adapter"],
                { cwd: session.configuration.cwd, env }
            )
        }),
        vscode.debug.registerDebugAdapterTrackerFactory("benchmark-python", {
            createDebugAdapterTracker: () => ({
                onDidSendMessage: ({ event, body }) => {
                    if (event === "stopped") output.stops.push(body.reason);
                    if (event === "exited") output.exited = body.exitCode;
                    if (event === "output" && body.category === "stdout") output.runtime += body.output;
                    if (event === "terminated") {
                        output.dapTerminated = true;
                        publish();
                    }
                },
                onError: (error) => {
                    if (!output.dapTerminated) {
                        output.error = String(error);
                        publish();
                    }
                }
            })
        }),
        vscode.debug.onDidTerminateDebugSession(() => { output.terminated = true; publish(); })
    );
    const fixture = path.join(path.dirname(state), "session_app.py");
    const line = Number(process.env.BENCH_EDITOR_BREAKPOINT);
    vscode.debug.addBreakpoints([
        new vscode.SourceBreakpoint(new vscode.Location(vscode.Uri.file(fixture), new vscode.Position(line - 1, 0)))
    ]);
};

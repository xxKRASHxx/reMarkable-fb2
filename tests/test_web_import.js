// Run with Node. Exercise the provider callback without a browser or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../scripts/sim/web-import.js"), "utf8");
const folder = "ffeeddcc-bbaa-9988-7766-554433221100";
const native = [], requests = [], messages = [], refreshes = [];
const state = {currentFolder: folder, loadCurrentFolderDocuments: id => refreshes.push(id)};
const handlers = {};
let cleanup;
const useWebImport = vm.runInNewContext(`(${source})`, {
    window: {
        addEventListener: (event, handler) => {handlers[event] = handler;},
        removeEventListener: event => {delete handlers[event];},
    },
    alert: text => messages.push(text),
    FormData: class {append(key, file) {this[key] = file;}},
    AbortSignal: {timeout: () => null},
    fetch: async (url, options) => {
        requests.push([url, options.method, options.credentials,
            options.headers["X-FB2-Destination"], options.body.file.name]);
        if (requests.length === 1) return {status: 202, json: () => ({status: "queued"})};
        if (requests.length === 2) {
            return {status: 201, json: () => ({status: "verified", uuid: folder, location: "My files/Books/Title"})};
        }
        if (requests.length === 4) {
            return {status: 409, json: () => ({status: "trash", uuid: folder, location: "Trash/Book"})};
        }
        throw Error("response lost");
    },
});
const hooks = {useEffect: run => {cleanup = run();}, useMemo: run => run(), useCallback: fn => fn};
const {importFiles} = useWebImport(hooks, {getState: () => state}, async files => {
    native.push(...files.map(file => file.name));
    state.currentFolder = "root"; // navigation during a mixed selection
});
const file = name => ({name, size: 10});

(async () => {
    await importFiles(["a.pdf", "a.Fb2", "b.EPUB", "b.fb2", "c.rmdoc", "noDotfb2", "x.fb2.zip"].map(file));
    assert.deepEqual(native, ["a.pdf", "b.EPUB", "c.rmdoc"]);
    assert.deepEqual(requests, ["a.Fb2", "b.fb2"].map(name => ["/upload", "POST", "same-origin", folder, name]));
    assert.deepEqual(refreshes, []);
    assert.match(messages[0], /Unsupported/);
    assert.match(messages[0], /a.Fb2: Queued/);
    assert.match(messages[0], /b.fb2: Verified at My files\/Books\/Title/);

    let prevented = 0;
    const files = [file("lost.fb2")];
    for (const type of ["dragover", "drop"]) {
        handlers[type]({type, preventDefault: () => ++prevented, dataTransfer: {files, types: ["Files"]}});
    }
    files.length = 0;
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(prevented, 2);
    assert.equal(requests.length, 3);
    assert.deepEqual(requests[2], ["/upload", "POST", "same-origin", "root", "lost.fb2"]);
    assert.deepEqual(refreshes, ["root"]);
    assert.match(messages[1], /Unconfirmed/);
    assert.equal(native.length, 3);
    state.currentFolder = undefined;
    await importFiles([file("unknown.fb2")]);
    assert.equal(requests.length, 3);
    state.currentFolder = "root";
    await importFiles([file("duplicate.fb2")]);
    assert.match(messages.at(-1), /Already in Trash: Trash\/Book/);
    assert.doesNotMatch(messages.at(-1), /Verified/);
    cleanup();
    assert.deepEqual(handlers, {});
})();

require("./test_native_import.js");

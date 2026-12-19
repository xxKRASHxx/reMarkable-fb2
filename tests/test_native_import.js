// No server. Optionally pipe the read-only firmware's assets/index.js to --stock-stdin.
const assert = require("node:assert/strict");
const {File} = require("node:buffer");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const {nativePage, useNativeImport} = require("../scripts/sim/native-import");

const folder = "ffeeddcc-bbaa-9988-7766-554433221100";
const sample = fs.readFileSync(path.join(__dirname, "../device-files/SampleFB2.fb2"));
const file = (name, bytes = sample) => new File([bytes], name);
const tick = () => new Promise(resolve => setImmediate(resolve));

function browser() {
    const state = {currentFolder: folder, selected: [], loadCurrentFolderDocuments() {}};
    const requests = [], messages = [], native = [], window = new EventTarget();
    const store = Object.assign(() => state, {getState: () => state});
    const hooks = {
        useCallback: fn => fn, useMemo: run => run(), useRef: current => ({current}),
        useState: value => [value, () => {}], useEffect: run => {hooks.cleanup = run();},
    };
    const context = {
        window, TextEncoder, FormData, AbortSignal, alert: message => messages.push(message),
        fetch: async (url, options) => {
            requests.push({url, options});
            return {status: 201};
        },
    };
    function mount(stock = files => native.push(...files)) {
        const hook = vm.runInNewContext(`(${useNativeImport})`, context);
        const originalExport = () => {};
        const result = hook(hooks, store, stock, originalExport);
        assert.equal(result.exportFile, originalExport);
        return result.importFiles;
    }
    function drag(type, files, types = ["Files"]) {
        const event = new Event(type, {cancelable: true});
        event.dataTransfer = {files, types};
        window.dispatchEvent(event);
        return event.defaultPrevented;
    }
    return {state, requests, messages, native, context, store, hooks, mount, drag};
}

async function checkPost({url, options}, original, destination) {
    assert.equal(url, "/upload");
    assert.equal(options.method, "POST");
    assert.equal(options.credentials, "same-origin");
    assert.equal(options.redirect, "error");
    assert.deepEqual({...options.headers}, {"X-FB2-Destination": destination});
    assert.equal(options.body.get("file"), original);
    // Round-trip actual multipart framing, including the filename and non-ASCII bytes.
    const wire = new Request("http://invalid.test/upload", options);
    const form = await wire.formData();
    assert.deepEqual([...form.keys()], ["file"]);
    const received = form.get("file");
    assert.equal(received.name, original.name);
    assert.deepEqual(await received.arrayBuffer(), await original.arrayBuffer());
}

test("picker delegates stock files and sends one original FB2 per request to the event folder", async () => {
    const b = browser();
    const native = [file("A.PDF"), file("B.epub"), file("c.RmDoc")];
    const books = [file("Книга.Fb2"), file("second.fb2", Buffer.from([0xef, 0xbb, 0xbf, 13, 10]))];
    const picker = b.mount(async files => {
        b.native.push(...files);
        b.state.currentFolder = "root";
    });
    const selection = [native[0], books[0], native[1], books[1], native[2], file("a.fb2.zip")];
    const done = picker(selection);
    selection.length = 0;
    await done;
    assert.equal(b.native.length, native.length);
    native.forEach((original, i) => assert.equal(b.native[i], original));
    assert.equal(b.requests.length, 2);
    await checkPost(b.requests[0], books[0], folder);
    await checkPost(b.requests[1], books[1], folder);
    assert.match(b.messages[0], /Unsupported/);
    assert.match(b.messages[0], /Книга.Fb2: Accepted by the upload handler/);
    assert.doesNotMatch(b.messages[0], /verified|queued|uuid|trash/i);
});

test("file drops snapshot root and bytes, ignore other drags, and detach on cleanup", async () => {
    const b = browser();
    b.mount();
    b.state.currentFolder = "root";
    const original = file("drop.fb2"), pdf = file("drop.pdf");
    const files = [pdf, original];
    assert.equal(b.drag("drop", files, ["text/plain"]), false);
    assert.equal(b.drag("dragover", files), true);
    assert.equal(b.requests.length, 0);
    assert.equal(b.drag("drop", files), true);
    files.length = 0;
    b.state.currentFolder = folder;
    await tick();
    assert.deepEqual(b.native, [pdf]);
    assert.equal(b.requests.length, 1);
    await checkPost(b.requests[0], original, "root");
    b.hooks.cleanup();
    assert.equal(b.drag("dragover", [original]), false);
    assert.equal(b.drag("drop", [original]), false);
});

test("native-only batches pass through unchanged; a stock error stops a mixed batch", async () => {
    const b = browser(), originals = [file("book.pdf"), file("note.rmdoc"), file("test.epub")];
    const picker = b.mount(files => {
        if (files !== originals) throw Error("interrupted");
        return "stock result";
    });
    assert.equal(await picker(originals), "stock result");
    await picker([...originals, file("book.fb2")]);
    assert.match(b.messages[0], /unconfirmed/i);
    assert.deepEqual(b.requests, []);
    await picker([file("other.fb2")]);
    assert.equal(b.requests.length, 1);
});

test("invalid names, sizes and destinations never reach either uploader", async () => {
    const b = browser(), picker = b.mount();
    const invalid = [".fb2", ".. .Fb2", "x/y.fb2", "x\\y.fb2", " x.fb2", "x.fb2 ", "x:y.fb2",
        'a".fb2', "a\n.fb2", "a%2F.fb2", "a\0.fb2", "я".repeat(118) + "a.fb2", "afB2", "x.fb2.zip"];
    await picker([...invalid.map(name => file(name)), file("empty.fb2", ""), file("large.fb2", Buffer.alloc(1048577))]);
    for (const id of [null, undefined, "", folder.toUpperCase(), "trash", "root\n", ["root"]]) {
        b.state.currentFolder = id;
        await picker([file("bad.fb2")]);
        assert.match(b.messages.at(-1), /Invalid/);
    }
    assert.deepEqual(b.native, []);
    assert.deepEqual(b.requests, []);
    b.state.currentFolder = folder;
    await picker([file("я".repeat(118) + ".fb2", Buffer.alloc(1048576))]);
    assert.equal(b.requests.length, 1);
});

test("rejection, ambiguous responses, lost connections and late success never trigger retries", async () => {
    const b = browser(), picker = b.mount();
    const controller = new AbortController();
    b.context.AbortSignal = {timeout: () => controller.signal};
    let attempts = 0, finish;
    b.context.fetch = async () => {
        if (++attempts === 1) return {status: 422};
        if (attempts === 2) return {status: 202};
        if (attempts === 3) throw Error("disconnected");
        return new Promise(resolve => {finish = resolve;});
    };
    await picker([file("a.fb2"), file("b.fb2"), file("c.fb2")]);
    assert.match(b.messages[0], /a.fb2: Not accepted \(HTTP 422\)/);
    assert.match(b.messages[0], /b.fb2: Unconfirmed/);
    assert.match(b.messages[0], /c.fb2: Unconfirmed/);
    const pending = picker([file("late.fb2")]);
    b.drag("drop", [file("late.fb2")]);
    assert.match(b.messages[1], /Not sent/);
    controller.abort();
    finish({status: 201});
    await pending;
    assert.match(b.messages[2], /late.fb2: Unconfirmed/);
    assert.equal(attempts, 4);
    assert.deepEqual(b.native, []);
});

test("unknown bytes keep the original page", () => {
    const unknown = Buffer.from("T.useMemo(()=>({exportFile:f,importFiles:p}),[f,p])");
    assert.equal(nativePage(unknown, true), unknown);
});

if (process.argv.includes("--stock-stdin")) {
    test("pinned firmware picker and provider: stock fallback, native delegation, FB2 selection and drop", async () => {
        const stock = fs.readFileSync(0);
        const adapted = nativePage(stock, true);
        assert.notEqual(adapted, stock, "required Paper Pro 3.27.1.0 assets/index.js");
        assert.equal(nativePage(stock), stock);
        assert.equal(nativePage(stock, false), stock);
        assert.equal(nativePage(stock, "true"), stock);
        // Evaluate only the two pinned components. Capture the real input's onChange.
        for (const asset of [stock, adapted]) {
            const b = browser();
            let input, provider;
            function jsx(type, props) {
                if (type === "input") input = props;
                return props;
            }
            const context = vm.createContext({...b.context, T: b.hooks, Nn: b.store, tS: {}, nS: () => provider,
                M: {jsx, jsxs: jsx}, Fr: 0, K2: 0, G2: 0, ve: 0, p2: 0, Cx: f => b.native.push(f)});
            const source = asset.toString("utf8");
            function component(start, end) {
                const from = source.indexOf(start) + start.length;
                return vm.runInContext(`(${source.slice(from, source.indexOf(end, from))})`, context)({});
            }
            provider = component(",G3=", ",nS=").value;
            component(",l5=", ",oS=");
            const pdf = file("a.pdf"), book = file("a.fb2");
            await input.onChange({target: {files: [pdf, book]}});
            assert.equal(b.drag("drop", [book]), asset === adapted);
            await tick();
            if (asset === stock) {
                assert.match(b.messages[0], /not supported/);
                assert.deepEqual(b.native, []);
                assert.deepEqual(b.requests, []);
            } else {
                assert.deepEqual(b.native, [pdf]);
                assert.equal(b.requests.length, 2);
                for (const request of b.requests) await checkPost(request, book, folder);
            }
        }
    });
}

// Feed the pinned web UI asset on stdin. These are request traces, not a
// simulation of Xochitl's controller or evidence that an import committed.
const assert = require("node:assert/strict");
const {File} = require("node:buffer");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const {nativePage, useNativeImport} = require("../scripts/sim/native-import");

const folder = "ffeeddcc-bbaa-9988-7766-554433221100";
const root = "/documents/", nested = root + folder;
const listing = (entries = []) => ({status: 200, json: async () => entries});
const withAsset = process.argv.includes("--stock-stdin");
const pinned = withAsset ? test : test.skip;
let source;
if (withAsset) {
    const asset = fs.readFileSync(0);
    assert.ok(nativePage(asset, true) !== asset, "required Paper Pro 3.27.1.0 assets/index.js");
    const js = asset.toString("utf8");
    // Keep the stock store, per-page API queue, listing, prefetch and upload functions.
    const start = js.indexOf("const _m="), end = js.indexOf(",Mx=", start);
    assert.ok(start >= 0 && end > start);
    source = js.slice(start, end);
}

function tab(fetch) {
    const messages = [];
    const hooks = {
        useRef: current => ({current}), useCallback: fn => fn, useMemo: fn => fn(), useEffect() {},
    };
    return vm.runInNewContext(`${source};
        const picker = (${useNativeImport})(hooks, Nn, undefined, undefined);
        ({state: Nn.getState, stockUpload: Cx, pick: picker.importFiles, messages})`, {
        v: {}, uw: {}, hooks, fetch, AbortSignal, FormData, TextEncoder, messages,
        alert: message => messages.push(message),
    });
}

pinned("stock prefetch lists a child last while the selection remains root", async () => {
    const urls = [];
    const page = tab(async url => {
        urls.push(url);
        return url === root ? listing([{ID: folder, Parent: "", Type: "CollectionType"}]) : listing();
    });
    await page.state().loadCurrentFolderDocuments("root");
    assert.deepEqual(urls, [root, nested]);
    assert.equal(page.state().currentFolder, "root");
});

pinned("a late stock listing can overwrite a newer folder choice", async () => {
    let finish;
    const page = tab(() => new Promise(resolve => {finish = resolve;}));
    const loading = page.state().loadCurrentFolderDocuments("root");
    page.state().setCurrentFolder(folder);
    assert.equal(page.state().currentFolder, folder);
    finish(listing());
    await loading;
    assert.equal(page.state().currentFolder, "root");
});

pinned("a failed stock listing stops the native POST despite a valid folder ID", async () => {
    const urls = [];
    const page = tab(async url => {
        urls.push(url);
        return {status: 404};
    });
    await assert.rejects(page.stockUpload(new File(["native"], "a.epub"), folder), /404/);
    assert.deepEqual(urls, [nested]);
});

pinned("navigation and another tab's native upload proceed while FB2 awaits a reply", async () => {
    const requests = [];
    let refuse;
    async function fetch(url, options) {
        requests.push([url, options.body?.get("file").name, options.headers?.["X-FB2-Destination"]]);
        if (!options.body) return listing();
        if (options.headers?.["X-FB2-Destination"]) return new Promise(resolve => {refuse = resolve;});
        return {status: 201};
    }
    const first = tab(fetch), second = tab(fetch);
    await first.state().loadCurrentFolderDocuments(folder);
    const pending = first.pick([new File(["source"], "a.fb2")]);
    await first.state().loadCurrentFolderDocuments("root");
    await second.stockUpload(new File(["native"], "b.epub"), "root");
    assert.deepEqual(first.messages, []);
    // Inject a pre-handoff refusal. Neither tab has a controller-state API.
    refuse({status: 409});
    await pending;
    assert.deepEqual(requests, [
        [nested, undefined, undefined], ["/upload", "a.fb2", folder],
        [root, undefined, undefined], [root, undefined, undefined],
        ["/upload", "b.epub", undefined],
    ]);
    assert.match(first.messages[0], /Not accepted \(HTTP 409\)/);
});

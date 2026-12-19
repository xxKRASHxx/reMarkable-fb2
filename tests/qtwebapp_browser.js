// Connected Chrome fixture. Only the pinned asset crosses stdin; no page is saved.
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const {createHash} = require("node:crypto");
const {once} = require("node:events");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const {createInterface} = require("node:readline");
const {chromium} = require("playwright-core");
const {nativePage} = require("../scripts/sim/native-import");

const booksId = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
const folder = "12345678-1234-abcd-89ab-123456789abc";
const sample = fs.readFileSync(path.join(__dirname, "../device-files/SampleFB2.fb2"));
const picker = {name: "Море.Fb2", mimeType: "application/octet-stream", buffer: sample};
const dropped = {...picker, name: "Drop.fb2", mimeType: "application/x-fictionbook+xml"};
const invalid = {...picker, name: "Broken.fb2", buffer: Buffer.from("<FictionBook>")};
const pdf = {name: "Doc.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7\n\0\n%%EOF\n")};
const hash = bytes => createHash("sha256").update(bytes).digest("hex");

// Decode a copy solely for assertions. The container receives the original
// browser multipart body, including its boundary, not a second FormData.
async function upload(req, expected, worker, lines) {
    const {file, destination, status} = expected;
    assert.equal(req.headers["x-fb2-destination"], destination);
    const length = Number(req.headers["content-length"]);
    assert.ok(length > 0 && length < 1024 * 1024 + 4096);
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = Buffer.concat(chunks);
    assert.equal(body.length, length);
    const form = await new Response(body, {headers: {"Content-Type": req.headers["content-type"]}}).formData();
    assert.deepEqual([...form.keys()], ["file"]);
    const received = form.get("file");
    assert.equal(received.name, file.name);
    assert.equal(received.type, file.mimeType);
    assert.ok(Buffer.from(await received.arrayBuffer()).equals(file.buffer), "Changed upload bytes");

    const headers = [];
    for (let i = 0; i < req.rawHeaders.length; i += 2) {
        headers.push(`${req.rawHeaders[i]}: ${req.rawHeaders[i + 1]}`);
    }
    const head = Buffer.from(`POST /upload HTTP/1.1\r\n${headers.join("\r\n")}\r\n\r\n`, "latin1");
    worker.stdin.write(Buffer.concat([head, body]).toString("base64") + "\n");
    const [actual, receipt] = JSON.parse((await lines.next()).value);
    assert.equal(actual, status);
    if (actual === 201) {
        assert.equal(receipt.source, hash(file.buffer));
        assert.equal(receipt.destination, destination || "");
        assert.equal(receipt.name, destination ? file.name.slice(0, -4) + ".epub" : file.name);
        assert.equal(receipt.type, destination ? "application/epub+zip" : file.mimeType);
        if (!destination) {
            assert.equal(receipt.sha256, hash(file.buffer));
            assert.equal(receipt.length, file.buffer.length);
        }
    } else {
        assert.deepEqual(receipt, {});
    }
    console.log(`Chrome POST ${file.name} -> ARM64 ${actual}`, receipt);
    return [actual, receipt];
}

async function exercise(browser, stock, worker, lines) {
    const adapted = nativePage(stock, true);
    assert.notEqual(adapted, stock, "Unrecognized pinned provider");
    let asset = nativePage(stock, false);
    assert.equal(asset, stock);
    const pending = [];
    const errors = [];
    let origin;
    const server = http.createServer(async (req, res) => {
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("Content-Security-Policy", "default-src 'none'; script-src 'self'; " +
                      "connect-src 'self'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'");
        try {
            assert.equal(`http://${req.headers.host}`, origin);
            if (req.method === "GET" && req.url === "/") {
                res.setHeader("Content-Type", "text/html; charset=utf-8");
                return res.end('<!doctype html><div id="root"></div><script type="module" src="/assets/index.js"></script>');
            }
            if (req.method === "GET" && req.url === "/assets/index.js") {
                res.setHeader("Content-Type", "text/javascript; charset=utf-8");
                return res.end(asset);
            }
            if (req.method === "GET" && req.url.startsWith("/documents/")) {
                const books = {ID: booksId, Type: "CollectionType", Parent: "", VissibleName: "Books"};
                const fiction = {ID: folder, Type: "CollectionType", Parent: booksId, VissibleName: "Fiction"};
                if (req.url === "/documents/") return res.end(JSON.stringify([books]));
                if (req.url === `/documents/${booksId}`) return res.end(JSON.stringify([fiction]));
                if (req.url === `/documents/${folder}`) return res.end("[]");
            }
            if (req.method !== "POST" || req.url !== "/upload") return res.writeHead(404).end();
            assert.equal(req.headers.origin, origin);
            assert.ok(pending.length, "Unexpected or duplicate POST");
            const [status, receipt] = await upload(req, pending.shift(), worker, lines);
            res.writeHead(status, {"Content-Type": "application/json"}).end(JSON.stringify(receipt));
        } catch (e) {
            errors.push(e);
            res.writeHead(500).end();
        }
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    origin = `http://127.0.0.1:${server.address().port}`;
    try {
        const page = await browser.newPage({serviceWorkers: "block"});
        page.setDefaultTimeout(10000);
        page.on("pageerror", error => errors.push(error));
        const books = page.getByText("Books", {exact: true});
        const select = async files => {
            const [chooser] = await Promise.all([
                page.waitForEvent("filechooser"), page.locator('[data-cy="import-button"]').click(),
            ]);
            await chooser.setFiles(files);
        };
        async function verify(action, message) {
            const [text] = await Promise.all([
                page.waitForEvent("dialog").then(async alert => {
                    await alert.accept();
                    return alert.message();
                }),
                action(),
            ]);
            if (errors.length) throw errors[0];
            assert.match(text, message);
            assert.equal(pending.length, 0, "Missing upload");
        }
        await page.goto(origin);
        await books.waitFor();
        await verify(() => select([picker]), /not supported/);
        asset = adapted;
        await page.reload();
        await books.waitFor();
        pending.push({file: picker, destination: "root", status: 201});
        await verify(() => select([picker]), /Accepted by the upload handler/);
        await books.click();
        await page.getByText("Fiction", {exact: true}).click();
        await page.locator('[data-cy="empty-folder-text"]').waitFor();
        pending.push({file: pdf, status: 201}, {file: dropped, destination: folder, status: 201});
        await verify(() => page.locator("body").drop({files: [pdf, dropped]}), /Accepted by the upload handler/);
        pending.push({file: invalid, destination: folder, status: 422});
        await verify(() => select([invalid]), /Not accepted \(HTTP 422\)/);
        await page.close();
        if (errors.length) throw errors[0];
    } finally {
        server.close();
        server.closeAllConnections();
    }
}

async function main() {
    assert.equal(require("playwright-core/package.json").version, "1.66.1");
    const stock = fs.readFileSync(0);
    const worker = spawn("docker", process.argv.slice(2), {stdio: ["pipe", "pipe", "inherit"]});
    const exit = once(worker, "exit");
    const lines = createInterface({input: worker.stdout})[Symbol.asyncIterator]();
    try {
        while (true) {
            const {done, value} = await lines.next();
            assert.ok(!done, "ARM64 fixture failed to start");
            if (value === "ARM64_READY") break;
            console.log(value);
        }
        const browser = await chromium.launch({
            channel: "chrome", chromiumSandbox: true,
            args: ["--disable-background-networking", "--disable-component-update",
                   "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1"],
        });
        try {
            console.log(`Testing Chrome ${browser.version()} against isolated ARM64 recorder`);
            await exercise(browser, stock, worker, lines);
        } finally {
            await browser.close();
        }
    } finally {
        worker.stdin.end();
        assert.equal((await exit)[0], 0, "ARM64 runner failed");
    }
    console.log("Connected Chrome picker, drop, native passthrough, rejection and stock fallback passed.");
}

main().catch(error => { console.error(error); process.exitCode = 1; });

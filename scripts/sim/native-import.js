// Standalone Node fixture only. No page delivery or readiness probe.
const {createHash} = require("node:crypto");
const stockDigest = "93b539f7163759a555263636376c045d2823372dd632cc4ff7f725723736a49b";
const provider = "T.useMemo(()=>({exportFile:f,importFiles:p}),[f,p])";

function nativePage(asset, ready) {
    if (ready !== true || createHash("sha256").update(asset).digest("hex") !== stockDigest) {
        return asset;
    }
    return Buffer.from(asset.toString("utf8").replace(provider, () => `(${useNativeImport})(T,Nn,p,f)`));
}

// Self-contained callback for the pinned Paper Pro 3.27.1.0 provider.
function useNativeImport(React, store, stockImport, exportFile) {
    const busy = React.useRef(false);

    function validBook({name, size}) {
        // Match the standalone recording handler's input and UTF-8 filename limits.
        return size > 0 && size <= 1024 * 1024 && name.trim() === name
            && new TextEncoder().encode(name).length <= 240 && /[^. ]/.test(name.slice(0, -4))
            && !/["/\\:\p{C}\p{Zl}\p{Zp}]|%(?:00|0a|0d|22|2f|5c)/iu.test(name);
    }

    async function upload(file, folder) {
        try {
            const body = new FormData();
            body.append("file", file);
            const signal = AbortSignal.timeout(30000);
            const response = await fetch("/upload", {
                method: "POST", credentials: "same-origin", redirect: "error", body, signal,
                headers: {"X-FB2-Destination": folder},
            });
            signal.throwIfAborted();
            if (response.status === 201) return "Accepted by the upload handler. Check the library for its location.";
            if ([400, 403, 409, 413, 415, 422, 507].includes(response.status)) {
                return `Not accepted (HTTP ${response.status}).`;
            }
        } catch {
            // The handler may have committed even if the response was lost.
        }
        return "Unconfirmed. Check the library before trying again.";
    }

    const importFiles = React.useCallback(async files => {
        // Capture both before the drag data store clears or navigation changes the folder.
        const folder = store.getState().currentFolder;
        const validDestination = typeof folder === "string"
            && /^(?:root|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/.test(folder);
        const native = [], books = [], messages = [];
        for (const file of Array.from(files || [])) {
            const name = file.name.toLowerCase();
            if (["pdf", "rmdoc", "epub"].some(ext => name.endsWith(ext))) {
                native.push(file); // Match the stock callback's suffix check.
            } else if (!name.endsWith(".fb2")) {
                messages.push(`${file.name}: Unsupported format.`);
            } else if (!validDestination || !validBook(file)) {
                messages.push(`${file.name}: Invalid filename, size or destination.`);
            } else if (busy.current) {
                messages.push(`${file.name}: Not sent. An FB2 upload is in progress.`);
            } else {
                books.push(file);
            }
        }
        if (!books.length && !messages.length) return stockImport(files);
        if (books.length) busy.current = true;
        try {
            if (native.length) await stockImport(native);
            for (const file of books) messages.push(`${file.name}: ${await upload(file, folder)}`);
        } catch {
            messages.push("Import unconfirmed. Check the library before trying again.");
        } finally {
            if (books.length) busy.current = false;
        }
        alert(messages.join("\n"));
    }, [stockImport, store]);

    React.useEffect(() => {
        function handleDrag(event) {
            if (!Array.from(event.dataTransfer?.types || []).includes("Files")) return;
            event.preventDefault();
            if (event.type === "drop") importFiles(event.dataTransfer.files);
        }
        window.addEventListener("dragover", handleDrag);
        window.addEventListener("drop", handleDrag);
        return () => {
            window.removeEventListener("dragover", handleDrag);
            window.removeEventListener("drop", handleDrag);
        };
    }, [importFiles]);
    return React.useMemo(() => ({exportFile, importFiles}), [exportFile, importFiles]);
}

module.exports = {nativePage, useNativeImport};

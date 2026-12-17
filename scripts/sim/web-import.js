// Inserted into the pinned stock provider by scripts.sim.web, never installed in the guest.
function useWebImport(React, store, stockImport, exportFile) {
    async function upload(file, folder) {
        const body = new FormData();
        body.append("file", file);
        try {
            const response = await fetch("/upload", {
                method: "POST", credentials: "same-origin", body,
                headers: {"X-FB2-Destination": folder},
                signal: AbortSignal.timeout(30000),
            });
            if (response.status === 201 || response.status === 409) {
                const {status, uuid, location} = await response.json();
                if (response.status === 201 && status === "verified" && uuid && location) {
                    return `Verified at ${location} (${uuid}).`;
                }
                if (response.status === 409 && status === "trash" && location) {
                    return `Already in Trash: ${location}. Restore it on the tablet.`;
                }
            } else if (response.status === 202) {
                const {status} = await response.json();
                if (status === "queued") return "Queued. Refresh later to check the library.";
            } else if (response.status === 422) {
                return "Import error. Check the guest job before retrying.";
            } else if ([400, 403, 413, 415, 503].includes(response.status)) {
                return `Not accepted (HTTP ${response.status}).`;
            }
        } catch {
            // The directory may already have been published. Never retry or send to stock.
        }
        return "Unconfirmed. Check the library and guest job before retrying.";
    }

    const importFiles = React.useCallback(async files => {
        // Both the drag data store and the selected folder can change after this event.
        const folder = store.getState().currentFolder;
        const native = [], books = [], messages = [];
        for (const file of Array.from(files || [])) {
            const name = file.name.toLowerCase();
            if (name.endsWith(".fb2")) {
                if (!/^(?:root|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/.test(folder)
                        || /["/\\\x00-\x1f]/.test(name) || !file.size || file.size > 15 * 1024 * 1024) {
                    messages.push(`${file.name}: Invalid name, size or destination.`);
                } else {
                    books.push(file);
                }
            } else if ([".pdf", ".epub", ".rmdoc"].some(ext => name.endsWith(ext))) {
                native.push(file);
            } else {
                messages.push(`${file.name}: Unsupported file format.`);
            }
        }
        if (native.length) await stockImport(native);
        // One serial port: do not spend the timeout waiting behind our own batch.
        for (const file of books) messages.push(`${file.name}: ${await upload(file, folder)}`);
        const current = store.getState();
        if (books.length && current.currentFolder === folder) current.loadCurrentFolderDocuments(folder);
        if (messages.length) alert(messages.join("\n"));
    }, [stockImport]);

    React.useEffect(() => {
        function handleDrag(event) {
            if (!Array.from(event.dataTransfer.types).includes("Files")) return;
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

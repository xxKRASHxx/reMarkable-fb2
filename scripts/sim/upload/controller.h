#pragma once

#include <QCryptographicHash>
#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QMutex>
#include <QScopeGuard>
#include <QTcpSocket>

#include <optional>
#include <poll.h>
#include <sys/socket.h>

// Test-only contract. Nothing in stock QtWebApp supplies this operation.
namespace fixture {
inline const QByteArray Books = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";
inline const QByteArray Fiction = "12345678-1234-abcd-89ab-123456789abc";

inline bool cancelled(QTcpSocket &socket) {
    pollfd peer{int(socket.socketDescriptor()), POLLRDHUP, 0};
    return peer.fd < 0 || poll(&peer, 1, 0) != 0;
}

// The harness drives barriers on a private control socket, never via HTTP.
struct Barrier {
    int fd = -1;
    QByteArray phase;

    bool wait(const QByteArray &at) const {
        if (phase != at)
            return true;
        pollfd control{fd, POLLIN, 0};
        char resume;
        return send(fd, "!", 1, MSG_NOSIGNAL) == 1 && poll(&control, 1, 1500) == 1 &&
               recv(fd, &resume, 1, MSG_DONTWAIT) == 1 && resume == '+';
    }
};

struct Selection {
    QByteArray id;
    int revision = -1;
};

// One simulated controller per application. Its directory mutations and its
// atomic import share a lock; browsing and conversion never hold it across I/O.
class RecordingController {
    QMutex mutex;
    bool capable = true;
    int revision = 0;
    QHash<QByteArray, QByteArray> parents{{Books, "root"}, {Fiction, Books}};
    QByteArray lastListing; // diagnostic only, never an import decision
    struct Document {
        QByteArray parent;
        QString name;
        QByteArray data;
    };
    QList<Document> documents;
    qint64 used = 0;
    int calls = 0;

    bool live(QByteArray id) const {
        for (int steps = 0; steps <= parents.size(); ++steps) {
            if (id == "root")
                return true;
            if (!parents.contains(id))
                return false; // deleted, trashed, missing ancestor or unknown
            id = parents.value(id);
        }
        return false;
    }

public:
    Selection capture(const QByteArray &id) {
        QMutexLocker guard(&mutex);
        return {id, capable && live(id) ? revision : -1};
    }

    int list(const QByteArray &id) {
        QMutexLocker guard(&mutex);
        if (!live(id))
            return 404;
        lastListing = id;
        return 200;
    }

    // Only the native path passes nullopt. An FB2 selection with no live
    // directory must never fall back to native or to the last listing.
    int importInto(const std::optional<Selection> &selected, QTcpSocket &socket, QJsonObject &receipt,
                   const QByteArray &bytes, QByteArray &recording, bool refuse) {
        if (!mutex.tryLock(250))
            return 503;
        auto unlock = qScopeGuard([this] { mutex.unlock(); });
        if (selected && (!capable || selected->revision != revision || !live(selected->id)))
            return 409;
        if (documents.size() >= 32 || used + bytes.size() > 16 * 1024 * 1024)
            return 503;
        if (cancelled(socket))
            return 499;
        ++calls;
        recording = "call\n";
        if (refuse)
            return 409;
        // Native passthrough has no inferred parent. For FB2, an actual
        // directory entry is required above, not merely a syntactically valid ID.
        const auto parent = selected ? selected->id : QByteArray{};
        documents.append(Document{parent, receipt["name"].toString(), bytes});
        used += bytes.size();
        receipt["destination"] = QString::fromLatin1(documents.last().parent);
        recording.append(bytes);
        return 201;
    }

    // Private fixture controls. No test commands are accepted from the web path.
    QJsonObject control(const QByteArray &op) {
        QMutexLocker guard(&mutex);
        if (op == "snapshot") {
            const auto saved = documents;
            QJsonObject result{{"calls", calls}, {"listing", QString::fromLatin1(lastListing)}};
            guard.unlock();
            QJsonArray records;
            for (const auto &doc : saved) {
                auto hash = QCryptographicHash::hash(doc.data, QCryptographicHash::Sha256);
                records.append(QJsonObject{{"parent", QString::fromLatin1(doc.parent)}, {"name", doc.name},
                                           {"length", doc.data.size()}, {"sha256", QString::fromLatin1(hash.toHex())}});
            }
            result["records"] = records;
            return result;
        }
        if (op == "move")
            parents[Fiction] = "root";
        else if (op == "delete")
            parents.remove(Fiction);
        else if (op == "trash")
            parents[Books] = "trash";
        else if (op == "restore")
            parents = {{Books, "root"}, {Fiction, Books}};
        else if (op == "disable")
            capable = false;
        else
            return {{"error", "unknown operation"}};
        ++revision; // conservatively invalidate every outstanding selection
        return {{"revision", revision}};
    }
};
} // namespace fixture

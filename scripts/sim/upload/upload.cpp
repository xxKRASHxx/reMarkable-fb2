// Accepted loopback connections only. No listener, firmware or storage API.
#include "controller.h"
#include "httprequesthandler.h"
#include "httpserverconfig.h"

#include <QCoreApplication>
#include <QCryptographicHash>
#include <QDeadlineTimer>
#include <QDir>
#include <QFileInfo>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QRegularExpression>
#include <QScopeGuard>
#include <QStorageInfo>
#include <QTemporaryDir>
#include <QThreadPool>

#include <csignal>
#include <fcntl.h>
#include <poll.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <unistd.h>

using namespace qtwebapp;
using namespace fixture;

namespace {
constexpr int MiB = 1024 * 1024;
constexpr int MaxInput = MiB;
constexpr int MaxOutput = 4 * MiB;
const QString Active = "/scratch/jobs/active";

QByteArray digest(const QByteArray &data) {
    return QCryptographicHash::hash(data, QCryptographicHash::Sha256).toHex();
}

// QtWebApp exposes the filename and temporary file but not the part MIME type.
// Retain it from the fixture's single browser-style part. Cross-check what the
// unmodified parser actually delivered; never substitute this peek for its file.
struct Part {
    QByteArray name, type, hash;
    qint64 size = 0;

    bool capture(const QByteArray &typeHeader, const QByteArray &body) {
        const QByteArray prefix = "multipart/form-data; boundary=";
        if (!typeHeader.startsWith(prefix))
            return false;
        const auto boundary = typeHeader.mid(prefix.size());
        if (boundary.isEmpty() || boundary.size() > 70 || boundary.contains('\r') || boundary.contains('\n'))
            return false;
        const auto marker = "--" + boundary;
        const auto start = marker + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"";
        const auto end = "\r\n" + marker + "--";
        const auto split = body.indexOf("\r\n\r\n");
        const auto finish = body.indexOf(end);
        if (!body.startsWith(start) || split < start.size() || split > 1024 || finish < split + 4 ||
            body.indexOf("\r\n" + marker) != finish ||
            (body.mid(finish) != end && body.mid(finish) != end + "\r\n"))
            return false;
        const auto header = body.mid(start.size(), split - start.size());
        const QByteArray separator = "\"\r\nContent-Type: ";
        const auto pos = header.indexOf(separator);
        if (pos <= 0 || pos > 240)
            return false;
        name = header.left(pos);
        type = header.mid(pos + separator.size());
        if (QString::fromUtf8(name).toUtf8() != name || name.contains('/') || name.contains('\\') ||
            name.contains('"') || type.isEmpty() || type.size() > 128)
            return false;
        for (unsigned char c : name + type)
            if (c < 32 || c == 127)
                return false;
        size = finish - split - 4;
        hash = digest(body.mid(split + 4, size));
        return size > 0;
    }
};

int run(QTcpSocket &socket, QDeadlineTimer deadline, const QString &program, const QStringList &args) {
    QProcess child;
    child.setStandardInputFile(QProcess::nullDevice());
    child.setStandardOutputFile(QProcess::nullDevice());
    child.setStandardErrorFile(QProcess::nullDevice());
    child.setChildProcessModifier([parent = getpid()] {
        const rlimit file{MaxOutput, MaxOutput};
        const rlimit memory{256 * MiB, 256 * MiB};
        if (setrlimit(RLIMIT_FSIZE, &file) || setrlimit(RLIMIT_AS, &memory) ||
            prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent)
            _exit(125);
    });
    child.start(program, args);
    if (!child.waitForStarted(500))
        return 500;
    while (child.state() != QProcess::NotRunning) {
        if (cancelled(socket) || deadline.hasExpired()) {
            child.kill();
            child.waitForFinished(500);
            return deadline.hasExpired() ? 504 : 499;
        }
        child.waitForFinished(20);
    }
    return child.exitStatus() == QProcess::NormalExit && child.exitCode() == 0 ? 0 : 422;
}

struct Attempt {
    RecordingController &controller;
    QString work;
    QString fault; // only for the original one-shot converter fault tests
    Barrier barrier;
    QByteArray recording;
};

class Adapter final : public HttpRequestHandler {
    QTcpSocket &socket;
    const Part &part;
    const Selection selected;
    Attempt &job;

    int accept(QFile &file, const QByteArray &name, const QByteArray &type,
               const std::optional<Selection> &parent, QJsonObject &receipt) {
        const auto length = file.size();
        const auto hash = digest(file.read(MaxOutput + 1));
        if (!file.seek(0) || file.pos() != 0)
            return 500;
        const auto bytes = file.read(MaxOutput + 1);
        if (bytes.size() != length || digest(bytes) != hash)
            return 500;
        if (!job.barrier.wait("before"))
            return 504;
        QJsonObject result{{"name", QString::fromUtf8(name)}, {"type", QString::fromUtf8(type)},
                           {"length", length}, {"sha256", QString::fromLatin1(hash)},
                           {"source", QString::fromLatin1(part.hash)}};
        const int status = job.controller.importInto(parent, socket, result, bytes,
                                                     job.recording, job.fault == "refuse");
        if (status == 201)
            receipt = result;
        return status;
    }

    int dispatch(HttpRequest &request, QJsonObject &receipt) {
        if (request.getMethod() == "GET" && request.getRawPath().startsWith("/documents/")) {
            auto folder = request.getRawPath().mid(11);
            if (!job.barrier.wait("listing"))
                return 504;
            return job.controller.list(folder.isEmpty() ? QByteArray("root") : folder);
        }
        auto *file = request.getUploadedFile("file");
        if (request.getMethod() != "POST" || request.getRawPath() != "/upload" ||
            request.getParameterMap().size() != 1 || request.getParameter("file") != part.name ||
            !file || file->size() != part.size || digest(file->read(MaxInput + 1)) != part.hash ||
            !file->seek(0))
            return 400;
        const auto dot = part.name.lastIndexOf('.');
        if (dot <= 0)
            return 400;
        const auto ext = part.name.mid(dot).toLower();
        if (ext == ".pdf" || ext == ".epub" || ext == ".rmdoc")
            return accept(*file, part.name, part.type, std::nullopt, receipt);
        if (ext != ".fb2")
            return 415;
        const auto name = QString::fromUtf8(part.name);
        static const QRegularExpression invalid(
            R"([:\p{C}\p{Zl}\p{Zp}]|%(?:00|0a|0d|22|2f|5c))", QRegularExpression::CaseInsensitiveOption);
        if (name.trimmed() != name || invalid.match(name).hasMatch() ||
            part.name.left(dot).replace(".", "").trimmed().isEmpty())
            return 400;
        const auto destinations = request.getHeaders("X-FB2-Destination");
        static const QRegularExpression folder(
            R"(\A(?:root|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\z)");
        if (destinations.size() != 1 || !folder.match(QString::fromLatin1(destinations.first())).hasMatch())
            return 400;
        if (selected.id != destinations.first() || selected.revision < 0)
            return 409;
        if (QStorageInfo(job.work).bytesAvailable() < MaxOutput + 65536)
            return 507;
        const auto input = file->fileName();
        const auto output = job.work + "/converted.epub";
        if (input.isEmpty() || QFileInfo(input).absolutePath() != job.work)
            return 500;
        QDeadlineTimer deadline(3000);
        int status = job.fault.isEmpty() || job.fault == "refuse"
            ? run(socket, deadline, "/tools/fb2-convert", {input, output})
            : run(socket, deadline, "/usr/local/bin/python3", {"-I", "/test/fault.py", job.fault, output});
        if (status)
            return status;
        if (int error = run(socket, deadline, "/tools/check-epub", {output}))
            return error;
        QFile epub(output);
        if (!epub.open(QIODevice::ReadOnly) || epub.size() <= 0 || epub.size() > MaxOutput)
            return 422;
        if (deadline.hasExpired())
            return 504;
        return accept(epub, part.name.left(dot) + ".epub", "application/epub+zip", selected, receipt);
    }

public:
    Adapter(QTcpSocket &s, const Part &p, const Selection &parent, Attempt &attempt)
        : socket(s), part(p), selected(parent), job(attempt) {}
    void service(HttpRequest &request, HttpResponse &response) override {
        QJsonObject receipt;
        const int code = dispatch(request, receipt);
        response.setStatus(code, code == 201 ? "Created" : code == 200 ? "OK" : "Rejected");
        body = QJsonDocument(receipt).toJson(QJsonDocument::Compact);
    }
    QByteArray body;
};

int receive(QTcpSocket &socket, HttpResponse &response, Attempt &job, QByteArray &body) {
    HttpServerConfig config;
    config.tmpDir = job.work + "/multipart-XXXXXX";
    config.maxRequestSize = 8192;
    config.maxMultipartSize = MaxInput + 4096;
    HttpRequest request(config);
    QDeadlineTimer deadline(2000);
    Part part;
    Selection selected;
    while (request.getStatus() != HttpRequest::complete) {
        if (request.getStatus() == HttpRequest::abort)
            return 413;
        if (deadline.hasExpired())
            return 408;
        if (request.getStatus() == HttpRequest::waitForBody && !part.size) {
            auto length = request.getHeader("content-length").toLongLong();
            if (length <= 0 || length >= config.maxMultipartSize ||
                request.getHeaders("content-length").size() != 1 || request.getHeaders("content-type").size() != 1 ||
                !request.getHeaders("transfer-encoding").isEmpty())
                return 400;
            selected = job.controller.capture(request.getHeader("X-FB2-Destination"));
            if (!job.barrier.wait("headers"))
                return 504;
            while (socket.bytesAvailable() < length)
                if (deadline.hasExpired() || !socket.waitForReadyRead(deadline.remainingTime()))
                    return 408;
            if (!part.capture(request.getHeader("content-type"), socket.peek(length)))
                return 400;
            if (part.size > MaxInput)
                return 413;
            // The parser holds both the whole body and the parsed file.
            if (QStorageInfo(job.work).bytesAvailable() < 2 * length + 65536)
                return 507;
        }
        if (!socket.bytesAvailable() && !socket.waitForReadyRead(deadline.remainingTime()))
            return 408;
        request.readFromSocket(&socket);
    }
    Adapter adapter(socket, part, selected, job);
    adapter.service(request, response);
    body = adapter.body;
    return 0;
}

bool handle(int fd, Attempt &job, bool busy = false) {
    QTcpSocket socket;
    if (!socket.setSocketDescriptor(fd) || !socket.peerAddress().isLoopback())
        return false;
    socket.setReadBufferSize(MaxInput + 16384);
    HttpResponse response(&socket);
    QByteArray body = "{}";
    int error = busy ? 503 : receive(socket, response, job, body);
    // The request, its files and the converted QFile have all gone out of
    // scope. A delayed reply can depend only on the committed owned record.
    if (!busy && !QDir(job.work).removeRecursively())
        return false;
    if (response.getStatusCode() == 201 && !job.barrier.wait("after")) {
        error = 504; // a commit happened, but the client cannot confirm it
        body = "{}";
    }
    if (error)
        response.setStatus(error, error == 504 ? "Unconfirmed" : "Rejected");
    if (!cancelled(socket)) {
        response.setHeader("Content-Type", "application/json");
        response.write(body, true);
        socket.disconnectFromHost();
    }
    if (job.recording.isEmpty())
        return true;
    QFile out;
    const int sink = job.barrier.fd < 0 ? STDOUT_FILENO : job.barrier.fd;
    return out.open(sink, QIODevice::WriteOnly) && out.write(job.recording) == job.recording.size()
        && out.flush();
}

// Test runner passes accepted loopback sockets and private evidence channels
// over a local sequenced socket. No listener or test-only HTTP endpoint.
int session(int control, RecordingController &controller) {
    QThreadPool workers;
    workers.setMaxThreadCount(2);
    for (;;) {
        char command[64];
        int fds[2];
        alignas(cmsghdr) char ancillary[CMSG_SPACE(sizeof(fds))];
        iovec part{command, sizeof(command)};
        msghdr message{};
        message.msg_iov = &part;
        message.msg_iovlen = 1;
        message.msg_control = ancillary;
        message.msg_controllen = sizeof(ancillary);
        const auto n = recvmsg(control, &message, MSG_CMSG_CLOEXEC);
        if (n == 0)
            break;
        if (n < 0 || (message.msg_flags & (MSG_CTRUNC | MSG_TRUNC)))
            return 1;
        const QByteArray op(command, n);
        if (auto *header = CMSG_FIRSTHDR(&message)) {
            if (header->cmsg_level != SOL_SOCKET || header->cmsg_type != SCM_RIGHTS ||
                header->cmsg_len != CMSG_LEN(sizeof(fds)))
                return 1;
            memcpy(fds, CMSG_DATA(header), sizeof(fds));
            const int client = fds[0], side = fds[1];
            const timeval timeout{2, 0};
            if (setsockopt(side, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)))
                return 1;
            auto task = [&controller, client, side, op](bool busy) {
                auto done = qScopeGuard([side] { close(side); });
                QTemporaryDir dir(Active + "/job-XXXXXX");
                Attempt job{controller, dir.path(), {}, {side, op}, {}};
                if (!dir.isValid() || !handle(client, job, busy))
                    qFatal("Isolated worker failed");
                if (busy)
                    dir.remove();
            };
            if (!workers.tryStart([task] { task(false); }))
                task(true);
        } else {
            const auto reply = QJsonDocument(controller.control(op)).toJson(QJsonDocument::Compact);
            if (send(control, reply.data(), reply.size(), MSG_NOSIGNAL) != reply.size())
                return 1;
        }
    }
    return workers.waitForDone(8000) ? 0 : 1;
}
} // namespace

int main(int argc, char **argv) {
    QCoreApplication app(argc, argv);
    if (argc != 3)
        return 1;
    const int fd = QString::fromLatin1(argv[1]).toInt();
    const QString mode = QString::fromLatin1(argv[2]);
    RecordingController controller;
    // /scratch is a private capped tmpfs. Only this session's active directory
    // can be reclaimed. The outer lock isolates processes, not destinations.
    int lock = open("/scratch/jobs", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (lock < 0)
        return 1;
    auto closeLock = qScopeGuard([lock] { close(lock); });
    Attempt job{controller, Active, mode, {}, {}};
    if (flock(lock, LOCK_EX | LOCK_NB) != 0)
        return mode == "--session" || !handle(fd, job, true);
    if (!QDir(Active).removeRecursively() || !QDir().mkdir(Active))
        return 1;
    if (mode == "--session") {
        const int result = session(fd, controller);
        return result || !QDir(Active).removeRecursively();
    }
    return !handle(fd, job);
}

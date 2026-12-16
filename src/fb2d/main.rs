mod archive;
mod drive;
mod epub;
mod inbox;
mod native;
mod queue;
mod storage;
mod worker;

use anyhow::{bail, ensure, Context, Result};
use rustix::event::{poll, PollFd, PollFlags, Timespec};
use rustix::fs::inotify::{self, CreateFlags, ReadFlags, Reader, WatchFlags};
use std::env;
use std::fs::{self, File};
use std::mem::MaybeUninit;
use std::os::unix::{ffi::OsStrExt, fs::PermissionsExt};
use std::path::PathBuf;
use std::time::Duration;

struct Config {
    root: PathBuf,
    library: PathBuf,
    drive: Option<PathBuf>,
    deleted: Option<(String, String)>,
    converter: PathBuf,
    registrar: Option<PathBuf>,
    wait_for_registrar: bool,
    timeout: Duration,
    once: bool,
}

impl Config {
    fn parse() -> Result<Self> {
        let mut config = Self {
            root: "/home/root/.local/share/remarkable-fb2".into(),
            library: PathBuf::new(),
            drive: None,
            deleted: None,
            converter: env::current_exe()?.with_file_name("fb2-convert"),
            registrar: None,
            wait_for_registrar: false,
            timeout: Duration::from_secs(120),
            once: false,
        };
        let mut args = env::args_os().skip(1);
        while let Some(arg) = args.next() {
            let mut value = || {
                args.next()
                    .with_context(|| format!("missing value for {arg:?}"))
            };
            match arg.to_str() {
                Some("--root") => config.root = value()?.into(),
                Some("--library") => config.library = value()?.into(),
                Some("--import-drive") => config.drive = Some(value()?.into()),
                Some("--confirm-deleted") => {
                    config.deleted = Some((
                        value()?.to_string_lossy().into_owned(),
                        value()?.to_string_lossy().into_owned(),
                    ));
                }
                Some("--converter") => config.converter = value()?.into(),
                Some("--registrar") => config.registrar = Some(value()?.into()),
                Some("--wait-for-registrar") => config.wait_for_registrar = true,
                Some("--timeout-secs") => {
                    config.timeout = Duration::from_secs(value()?.to_string_lossy().parse()?);
                    ensure!(!config.timeout.is_zero(), "timeout must be positive");
                }
                Some("--once") => config.once = true,
                Some("--help" | "-h") => {
                    println!("fb2d [--root PATH] [--library PATH] [--converter PATH] [--registrar PATH [--wait-for-registrar]] [--timeout-secs N] [--once] [--import-drive PATH | --confirm-deleted UUID SHA256]\n\
                              --wait-for-registrar probes PATH --ready before recording registration intent.\n\
                              --import-drive scans PATH/Import once, leaving the drive untouched.\n\
                              --confirm-deleted permanently removes the private copy. Use only after independently confirming permanent native deletion.");
                    std::process::exit(0);
                }
                _ => bail!("unknown argument: {arg:?}"),
            }
        }
        ensure!(
            config.deleted.is_none() || config.drive.is_none(),
            "choose one operation"
        );
        ensure!(
            !config.wait_for_registrar || config.registrar.is_some(),
            "--wait-for-registrar requires --registrar"
        );
        Ok(config)
    }
}

fn main() -> Result<()> {
    let mut config = Config::parse()?;
    // SAFETY: set the process umask before creating files or spawning workers.
    unsafe { libc::umask(0o077) };
    if let Some(mount) = &config.drive {
        let mut existing = std::path::absolute(&config.root)?;
        while !existing.try_exists()? {
            ensure!(existing.pop(), "invalid root");
        }
        ensure!(
            !existing.canonicalize()?.starts_with(mount.canonicalize()?),
            "private root cannot be on import drive"
        );
    }
    fs::create_dir_all(&config.root)?;
    config.root = config.root.canonicalize()?;
    let root = &config.root;
    config.library = if config.library.as_os_str().is_empty() {
        root.parent()
            .context("invalid private root")?
            .join("remarkable/xochitl")
    } else {
        std::path::absolute(&config.library)?
    };
    if storage::present(&config.library)? {
        ensure!(
            config.library.symlink_metadata()?.is_dir(),
            "invalid native library"
        );
        config.library = config.library.canonicalize()?;
    }
    ensure!(
        !root.starts_with(&config.library)
            && ![
                "library",
                "jobs",
                "registration",
                "staging",
                "inbox",
                "rejected",
                "pending",
                "legacy",
                "finished"
            ]
            .iter()
            .any(|dir| config.library.starts_with(root.join(dir))),
        "native and private storage must be separate"
    );
    let lock = File::open(root)?;
    lock.try_lock().context("another fb2d owns this root")?;
    ensure!(
        lock.metadata()?.permissions().mode() & 0o077 == 0,
        "use a private (0700) --root"
    );
    let inbox = root.join("inbox");
    for dir in [
        &inbox,
        &root.join("staging"),
        &root.join("jobs"),
        &root.join("rejected"),
        &root.join("library"),
    ] {
        fs::create_dir_all(dir)?;
        ensure!(dir.symlink_metadata()?.is_dir(), "not a directory: {dir:?}");
    }
    lock.sync_all()?;
    archive::finish(root)?;
    let mut index = archive::Index::load(root)?;
    if let Some((id, digest)) = &config.deleted {
        return archive::confirm_deleted(&config, id, digest);
    }
    if let Some(mount) = &config.drive {
        drive::scan(root, mount)?;
    }

    // Install the watch first, so no rename can fall between scanning and watching.
    // Across downtime the producer contract is essential: only completed, closed
    // files may ever have a final name in inbox/. Stage on the same filesystem.
    let fd = inotify::init(CreateFlags::NONBLOCK | CreateFlags::CLOEXEC)?;
    inotify::add_watch(&fd, &inbox, WatchFlags::MOVED_TO | WatchFlags::MOVE_SELF)?;
    let mut buffer = [MaybeUninit::uninit(); 8192];
    let mut watch = Reader::new(&fd, &mut buffer);
    inbox::recover(&config, &index)?;
    for entry in fs::read_dir(&inbox)? {
        inbox::accept(&config, &index, &entry?.path())?;
    }
    eprintln!("watching {}", inbox.display());
    let mut retry = queue::process(&config, &mut index)?;
    if config.once || config.drive.is_some() {
        return Ok(());
    }
    let delay = Timespec {
        tv_sec: 5,
        tv_nsec: 0,
    };
    loop {
        // Avoid waking an idle tablet unless there is a retry due.
        let mut changed = poll(
            &mut [PollFd::new(&fd, PollFlags::IN)],
            retry.then_some(&delay),
        )? == 0;
        loop {
            let event = match watch.next() {
                Ok(event) => event,
                Err(rustix::io::Errno::AGAIN) => break,
                Err(err) => return Err(err.into()),
            };
            // Restart under systemd and rescan if the watch or events were lost.
            ensure!(
                !event.events().intersects(
                    ReadFlags::IGNORED | ReadFlags::MOVE_SELF | ReadFlags::QUEUE_OVERFLOW
                ),
                "inbox watch lost"
            );
            if let Some(name) = event.file_name() {
                let path = inbox.join(std::ffi::OsStr::from_bytes(name.to_bytes()));
                changed |= inbox::accept(&config, &index, &path)?;
            }
        }
        if changed {
            retry = queue::process(&config, &mut index)?;
        }
    }
}

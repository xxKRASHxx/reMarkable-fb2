mod epub;
mod queue;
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
    converter: PathBuf,
    registrar: Option<PathBuf>,
    timeout: Duration,
    once: bool,
}

impl Config {
    fn parse() -> Result<Self> {
        let mut config = Self {
            root: "/home/root/.local/share/remarkable-fb2".into(),
            converter: env::current_exe()?.with_file_name("fb2-converter"),
            registrar: None,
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
                Some("--converter") => config.converter = value()?.into(),
                Some("--registrar") => config.registrar = Some(value()?.into()),
                Some("--timeout-secs") => {
                    config.timeout = Duration::from_secs(value()?.to_string_lossy().parse()?);
                    ensure!(!config.timeout.is_zero(), "timeout must be positive");
                }
                Some("--once") => config.once = true,
                Some("--help" | "-h") => {
                    println!("fb2d [--root PATH] [--converter PATH] [--registrar PATH] [--timeout-secs N] [--once]");
                    std::process::exit(0);
                }
                _ => bail!("unknown argument: {arg:?}"),
            }
        }
        Ok(config)
    }
}

fn main() -> Result<()> {
    let mut config = Config::parse()?;
    // SAFETY: set the process umask before creating files or spawning workers.
    unsafe { libc::umask(0o077) };
    fs::create_dir_all(&config.root)?;
    config.root = config.root.canonicalize()?;
    let root = &config.root;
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
    ] {
        fs::create_dir_all(dir)?;
        ensure!(dir.symlink_metadata()?.is_dir(), "not a directory: {dir:?}");
    }
    lock.sync_all()?;

    // Install the watch first, so no rename can fall between scanning and watching.
    // Across downtime the producer contract is essential: only completed, closed
    // files may ever have a final name in inbox/. Stage on the same filesystem.
    let fd = inotify::init(CreateFlags::NONBLOCK | CreateFlags::CLOEXEC)?;
    inotify::add_watch(&fd, &inbox, WatchFlags::MOVED_TO | WatchFlags::MOVE_SELF)?;
    let mut buffer = [MaybeUninit::uninit(); 8192];
    let mut watch = Reader::new(&fd, &mut buffer);
    queue::recover(root)?;
    for entry in fs::read_dir(&inbox)? {
        queue::accept(root, &entry?.path())?;
    }
    eprintln!("watching {}", inbox.display());
    let mut retry = queue::process(&config)?;
    if config.once {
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
                changed |= queue::accept(root, &path)?;
            }
        }
        if changed {
            retry = queue::process(&config)?;
        }
    }
}

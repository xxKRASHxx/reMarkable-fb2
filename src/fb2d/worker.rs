use anyhow::{bail, Context, Result};
use std::io;
use std::os::unix::process::CommandExt;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

pub const MAX_OUTPUT: u64 = 128 * 1024 * 1024;

pub fn spawn(command: &mut Command) -> Result<Child> {
    command.stdin(Stdio::null()).process_group(0);
    let parent = std::process::id() as libc::pid_t;
    let limit = libc::rlimit {
        rlim_cur: MAX_OUTPUT,
        rlim_max: MAX_OUTPUT,
    };
    // SAFETY: only direct syscalls and errno access between fork and exec.
    unsafe {
        command.pre_exec(move || {
            if libc::setrlimit(libc::RLIMIT_FSIZE, &limit) != 0
                || libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL) != 0
            {
                return Err(io::Error::last_os_error());
            }
            if libc::getppid() != parent {
                return Err(io::Error::from_raw_os_error(libc::ECHILD));
            }
            Ok(())
        });
    }
    command
        .spawn()
        .with_context(|| format!("start {:?}", command.get_program()))
}

pub fn wait(mut child: Child, timeout: Duration) -> Result<ExitStatus> {
    let start = Instant::now();
    loop {
        if let Some(status) = child.try_wait()? {
            return Ok(status);
        }
        if start.elapsed() >= timeout {
            // SAFETY: the unreaped leader's PID is also the worker's own PGID.
            unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL) };
            child.wait()?;
            bail!("worker timed out after {timeout:?}");
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

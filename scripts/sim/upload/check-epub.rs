#[path = "../epub.rs"]
mod epub;

mod worker {
    pub const MAX_OUTPUT: u64 = 4 * 1024 * 1024;
}

fn main() -> anyhow::Result<()> {
    let path = std::env::args_os().nth(1).expect("expected one EPUB path");
    epub::validate(std::path::Path::new(&path))
}

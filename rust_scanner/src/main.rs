use std::collections::VecDeque;
use std::env;
use std::fs::{self, Metadata};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::thread;

#[cfg(unix)]
fn entry_bytes(meta: &Metadata) -> u64 {
    use std::os::unix::fs::MetadataExt;
    meta.blocks().saturating_mul(512)
}

#[cfg(not(unix))]
fn entry_bytes(meta: &Metadata) -> u64 {
    meta.len()
}

fn walk_iterative(root: &Path) -> u64 {
    let mut sum: u64 = 0;
    let mut stack = vec![root.to_path_buf()];
    while let Some(dir) = stack.pop() {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let Ok(meta) = fs::symlink_metadata(entry.path()) else {
                continue;
            };
            let ft = meta.file_type();
            if ft.is_symlink() {
                sum = sum.saturating_add(entry_bytes(&meta));
            } else if ft.is_dir() {
                sum = sum.saturating_add(entry_bytes(&meta));
                stack.push(entry.path());
            } else {
                sum = sum.saturating_add(entry_bytes(&meta));
            }
        }
    }
    sum
}

fn expand_dir(idx: usize, dir: &Path, totals: &[AtomicU64], out: &mut Vec<(usize, PathBuf)>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    let mut local_bytes: u64 = 0;
    for entry in entries.flatten() {
        let path = entry.path();
        let Ok(meta) = fs::symlink_metadata(&path) else {
            continue;
        };
        let ft = meta.file_type();
        local_bytes = local_bytes.saturating_add(entry_bytes(&meta));
        if ft.is_dir() && !ft.is_symlink() {
            out.push((idx, path));
        }
    }
    totals[idx].fetch_add(local_bytes, Ordering::Relaxed);
}

fn main() {
    let targets: Vec<PathBuf> = env::args_os().skip(1).map(PathBuf::from).collect();
    if targets.is_empty() {
        return;
    }

    let totals: Vec<AtomicU64> = (0..targets.len()).map(|_| AtomicU64::new(0)).collect();
    let mut level1: Vec<(usize, PathBuf)> = Vec::new();

    for (idx, target) in targets.iter().enumerate() {
        let Ok(meta) = fs::symlink_metadata(target) else {
            continue;
        };
        totals[idx].fetch_add(entry_bytes(&meta), Ordering::Relaxed);
        let ft = meta.file_type();
        if ft.is_dir() && !ft.is_symlink() {
            expand_dir(idx, target, &totals, &mut level1);
        }
    }

    // Expand one more level so huge bundles split cleanly across worker threads.
    let mut work: VecDeque<(usize, PathBuf)> = VecDeque::new();
    for (idx, sub) in level1 {
        let mut children: Vec<(usize, PathBuf)> = Vec::new();
        expand_dir(idx, &sub, &totals, &mut children);
        for item in children {
            work.push_back(item);
        }
    }

    let queue = Mutex::new(work);
    let workers = thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
        .clamp(2, 16);

    thread::scope(|scope| {
        for _ in 0..workers {
            scope.spawn(|| loop {
                let next = {
                    let mut guard = queue.lock().unwrap();
                    guard.pop_front()
                };
                let Some((idx, dir)) = next else {
                    break;
                };
                let sub_total = walk_iterative(&dir);
                totals[idx].fetch_add(sub_total, Ordering::Relaxed);
            });
        }
    });

    let stdout = io::stdout();
    let mut out = io::BufWriter::new(stdout.lock());
    for (idx, target) in targets.iter().enumerate() {
        let bytes = totals[idx].load(Ordering::Relaxed);
        let _ = writeln!(out, "{}\t{}", bytes, target.to_string_lossy());
    }
}

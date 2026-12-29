// 只有发布构建嵌入了受信公钥才检查固定渠道。网页、环境和工程均无法更换更新地址或密钥。
use crate::{confirm, notice, shutdown, Desktop};
use std::{sync::atomic::Ordering, thread, time::Duration};
use tauri::{AppHandle, Manager};
use tauri_plugin_updater::{Update, UpdaterExt};

pub const KEY: Option<&str> = option_env!("VE_UPDATER_PUBKEY");
const ENDPOINT: &str =
    "https://github.com/converged-today/Vibe-Engineering-CE/releases/latest/download/latest.json";

pub fn check(app: &AppHandle, background: bool) {
    let Some(key) = KEY.filter(|k| !k.trim().is_empty()) else {
        if !background {
            let app = app.clone();
            thread::spawn(move || {
                notice(
                    &app,
                    "当前为本地构建，未配置签名更新。请使用可信安装包或在源码目录重新构建。",
                )
            });
        }
        return;
    };
    let app = app.clone();
    if app.state::<Desktop>().checking.swap(true, Ordering::SeqCst) {
        return;
    }
    thread::spawn(move || {
        if let Err(msg) = run(&app, key, background) {
            if !background {
                notice(&app, &msg);
            }
        }
        app.state::<Desktop>()
            .checking
            .store(false, Ordering::SeqCst);
    });
}

fn run(app: &AppHandle, key: &str, background: bool) -> Result<(), String> {
    let updater = app
        .updater_builder()
        .pubkey(key)
        .timeout(Duration::from_secs(90))
        .endpoints(vec![ENDPOINT.parse().map_err(|_| "更新地址无效。")?])
        .and_then(|b| b.build())
        .map_err(|_| "未能载入更新配置。")?;
    let found = tauri::async_runtime::block_on(updater.check())
        .map_err(|_| "无法获取更新，请检查网络和发布渠道。")?;
    let Some(version) = found else {
        if !background {
            notice(app, "当前已是最新版本。");
        }
        return Ok(());
    };
    if version.download_url.scheme() != "https" {
        return Err("更新附件必须使用 HTTPS。".into());
    }
    if !confirm(
        app,
        &format!(
            "发现版本 {}。下载并核对签名？保存和重启会另行确认。",
            version.version
        ),
        "下载更新",
    ) {
        return Ok(());
    }
    let download = tauri::async_runtime::block_on(version.download(|_, _| {}, || {}));
    match download {
        Ok(bytes) => {
            if confirm(
                app,
                "更新已通过签名核验。保存当前工程并重启安装？",
                "保存并更新",
            ) {
                shutdown(app, Some((version, bytes)));
            }
        }
        Err(_) => notice(app, "下载或签名验证失败，未安装更新。"),
    }
    Ok(())
}

pub fn install(app: &AppHandle, version: Update, bytes: Vec<u8>) {
    if version.install(bytes).is_err() {
        notice(app, "未能安装更新。工程已保存，请重新打开原版本。");
        app.exit(1);
    } else {
        app.restart();
    }
}

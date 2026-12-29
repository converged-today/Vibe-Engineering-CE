// 第 02、05、09 章。桌面窗口仅显示本次启动的回环服务。不给网页开放 Tauri 命令。
use crate::Desktop;
use serde_json::Value;
use std::{
    path::PathBuf,
    sync::{atomic::Ordering, mpsc},
    thread,
    time::{Duration, Instant},
};
use tauri::{
    webview::{DownloadEvent, NewWindowResponse},
    AppHandle, Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent,
};

fn local(url: &Url, port: u16) -> bool {
    url.scheme() == "http"
        && url.host_str() == Some("127.0.0.1")
        && url.port_or_known_default() == Some(port)
        && url.username().is_empty()
        && url.password().is_none()
}

pub fn show(app: &AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.unminimize();
        let _ = w.show();
        let _ = w.set_focus();
    }
}

pub fn eval(w: &WebviewWindow, script: &str) -> Result<Value, String> {
    let (tx, rx) = mpsc::channel();
    w.eval_with_callback(script, move |result| {
        let _ = tx.send(result);
    })
    .map_err(|_| "窗口暂不可用。")?;
    let data = rx
        .recv_timeout(Duration::from_secs(25))
        .map_err(|_| "未能核对窗口，请保留草稿。")?;
    serde_json::from_str(&data).map_err(|_| "窗口回执无效。".into())
}

pub fn save(w: &WebviewWindow) -> Result<(), String> {
    w.eval(include_str!("save.js"))
        .map_err(|_| "未能启动保存。")?;
    let deadline = Instant::now() + Duration::from_secs(45);
    while Instant::now() < deadline {
        thread::sleep(Duration::from_millis(100));
        match eval(w, "window.__veSaveAttempt?.status || 'loading'")?.as_str() {
            Some("saved") => return Ok(()),
            Some("saving") => continue,
            Some("empty") => return Err("未打开工程，请先核对本机服务。".into()),
            Some("cad") => return Err("CAD 尚未保存，请回到编辑器检查原生草稿。".into()),
            Some("cae") => {
                let name = eval(
                    w,
                    "String(window.VE?.caeEditLocation?.() || '').slice(0,100)",
                )?;
                return Err(format!(
                    "请回到 {} 的 VibeCAE 工作页，处理未应用的表单、会话草稿或网格任务。",
                    name.as_str()
                        .filter(|s| !s.is_empty())
                        .unwrap_or("当前工程")
                ));
            }
            Some("statics") => {
                let name = eval(
                    w,
                    "String(window.VE?.staticEditLocation?.() || '').slice(0,160)",
                )?;
                return Err(format!(
                    "{} 的静力工作页仍有修改。请在「预检查」中应用并保存，或放弃工作页草稿。",
                    name.as_str()
                        .filter(|s| !s.is_empty())
                        .unwrap_or("当前工程")
                ));
            }
            _ => return Err("工程尚未确认保存，请先处理弹窗、未应用的编辑或保存错误。".into()),
        }
    }
    Err("保存超时，请核对工作区。".into())
}

fn destination(path: &std::path::Path, app: &AppHandle) -> Option<PathBuf> {
    let name = path.file_name()?;
    if name.is_empty() || name.to_string_lossy().contains(['\\', '/', ':']) {
        return None;
    }
    let host = app.state::<Desktop>();
    let dir = match &host.probe {
        Some(probe) => probe.0.path().to_owned(),
        None => app.path().download_dir().ok()?,
    };
    for i in 0..1000 {
        let dest = if i == 0 {
            dir.join(name)
        } else {
            dir.join(format!("{i}-{}", name.to_string_lossy()))
        };
        if dest
            .symlink_metadata()
            .is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound)
        {
            return Some(dest);
        }
    }
    None
}

pub fn open(app: &AppHandle, port: u16) -> Result<WebviewWindow, String> {
    let url = Url::parse(&format!("http://127.0.0.1:{port}/")).map_err(|_| "服务地址无效。")?;
    let size = app
        .primary_monitor()
        .ok()
        .flatten()
        .map(|m| {
            let s = m.work_area().size.to_logical::<f64>(m.scale_factor());
            (
                (s.width - 40.).clamp(720., 1440.),
                (s.height - 60.).clamp(500., 900.),
            )
        })
        .unwrap_or((1280., 800.));
    let handle = app.clone();
    let builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
        .title("Vibe Engineering CE")
        .inner_size(size.0, size.1)
        .min_inner_size(720., 500.)
        .center()
        .theme(Some(tauri::Theme::Light))
        .background_color(tauri::webview::Color(248, 250, 255, 255))
        .disable_drag_drop_handler()
        .initialization_script("window.__VE_TAURI__=true;")
        .on_navigation(move |url| {
            local(url, port) || matches!(url.scheme(), "blob" | "about" | "data")
        })
        .on_document_title_changed(|w, title| {
            if title.ends_with("Vibe Engineering CE") {
                let _ = w.set_title(&title);
            }
        })
        .on_new_window(move |target, _| {
            let Ok(manual) = Url::parse(&format!("http://127.0.0.1:{port}/02-开发文档.html"))
            else {
                return NewWindowResponse::Deny;
            };
            if target == manual {
                let app = handle.clone();
                thread::spawn(move || {
                    if let Some(existing) = app.get_webview_window("manual") {
                        let _ = existing.unminimize();
                        let _ = existing.set_focus();
                        return;
                    }
                    let _ = WebviewWindowBuilder::new(
                        &app,
                        "manual",
                        WebviewUrl::External(manual.clone()),
                    )
                    .title("开发文档 · Vibe Engineering CE")
                    .inner_size(1000., 740.)
                    .on_new_window(|_, _| NewWindowResponse::Deny)
                    .on_navigation(move |url| {
                        url.origin() == manual.origin() && url.path() == manual.path()
                    })
                    .build();
                });
            }
            NewWindowResponse::Deny
        })
        .on_download(move |web, event| {
            let host = web.state::<Desktop>();
            match event {
                DownloadEvent::Requested {
                    url,
                    destination: target,
                } => {
                    if !(local(&url, port)
                        || url.scheme() == "blob"
                        || [
                            "data:image/png;base64,",
                            "data:image/jpeg;base64,",
                            "data:application/pdf;base64,",
                        ]
                        .iter()
                        .any(|s| url.as_str().starts_with(s)))
                        || host.saving.load(Ordering::SeqCst)
                    {
                        return false;
                    }
                    let Some(path) = destination(target, web.app_handle()) else {
                        return false;
                    };
                    *target = path;
                    host.downloads.fetch_add(1, Ordering::SeqCst);
                }
                DownloadEvent::Finished { success, .. } => {
                    let _ = host
                        .downloads
                        .try_update(Ordering::SeqCst, Ordering::SeqCst, |v| v.checked_sub(1));
                    let msg = if success {
                        "文件已导出到下载目录。"
                    } else {
                        "文件导出未完成，请重试。"
                    };
                    let _ = web.eval(format!("window.VE?.toast('{msg}')"));
                }
                _ => {}
            }
            true
        });
    #[cfg(target_os = "macos")]
    let builder = builder
        .title_bar_style(tauri::TitleBarStyle::Transparent)
        .initialization_script("window.__VE_MAC__=true;");
    let w = builder
        .build()
        .map_err(|e| format!("无法创建工作台窗口，请核对系统 WebView。{e}"))?;
    let handle = app.clone();
    w.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            api.prevent_close();
            if let Some(w) = handle.get_webview_window("main") {
                let _ = w.hide();
            }
        }
    });
    Ok(w)
}

pub fn ready(w: &WebviewWindow) -> Result<(), String> {
    let deadline = Instant::now() + Duration::from_secs(50);
    while Instant::now() < deadline {
        thread::sleep(Duration::from_millis(180));
        let js = r#"(() => {
          if (document.querySelector('#shell>[role=alert]')) return 'failed'
          const id=window.VE?.session?.workspace
          if(!id || !document.querySelector('.ve-nav') || !window.VE?.actions?.setup)return false
          if(!window.__veOriginalWorkspace) Object.defineProperty(window,'__veOriginalWorkspace',{value:id})
          return true
        })()"#;
        match eval(w, js) {
            Ok(value) if value == true => return Ok(()),
            Ok(value) if value == "failed" => break,
            _ => {}
        }
    }
    Err("工作台未能完成加载，请检查本机服务和工作区。".into())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restrict_origin() {
        let accepts = |url: &str| local(&Url::parse(url).unwrap(), 18765);
        assert!(accepts("http://127.0.0.1:18765/"));
        assert!(!accepts("http://127.0.0.1:18766/"));
        assert!(!accepts("https://example.org:18765/"));
        assert!(!accepts("http://localhost:18765/"));
    }
}

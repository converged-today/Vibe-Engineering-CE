// 第 05 章 AC-040/042。关闭窗口只收起，不停止、重派、采信或恢复派发。
use crate::{notice, request_exit, update, window, Desktop};
use std::{sync::atomic::Ordering, thread, time::Duration};
use tauri::{
    menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Manager,
};
use tauri_plugin_notification::NotificationExt;

pub fn install(app: &AppHandle) -> tauri::Result<()> {
    let item = |id: &str, title: &str| MenuItem::with_id(app, id, title, true, None::<&str>);
    let status = MenuItem::with_id(app, "state", "正在连接本机服务…", false, None::<&str>)?;
    let show = item("show", "显示工作台")?;
    let jobs = item("jobs", "查看作业")?;
    let pause = item("pause", "暂停派发")?;
    pause.set_enabled(false)?;
    let notify = CheckMenuItem::with_id(app, "notify", "后台失败提醒", true, false, None::<&str>)?;
    let settings = item("setup", "本机配置")?;
    let tools = item("tools", "打开工具目录")?;
    let assistant = item("assistant", "打开助手目录")?;
    assistant.set_enabled(app.state::<Desktop>().options.agent_home.is_some())?;
    let workspace = item("workspace", "打开工程目录")?;
    let check = item("update", "检查更新…")?;
    let quit = item("quit", "保存并退出…")?;
    let separator = PredefinedMenuItem::separator(app)?;
    let end = PredefinedMenuItem::separator(app)?;
    let menu = Menu::with_items(
        app,
        &[
            &status, &separator, &show, &jobs, &pause, &notify, &settings, &tools, &assistant,
            &workspace, &check, &end, &quit,
        ],
    )?;
    let icon = tauri::image::Image::from_bytes(include_bytes!("../icons/32x32.png"))?;
    TrayIconBuilder::with_id("ve")
        .icon(icon)
        .tooltip("Vibe Engineering CE")
        .menu(&menu)
        .show_menu_on_left_click(cfg!(target_os = "macos"))
        .on_tray_icon_event(|tray, event| {
            if cfg!(windows)
                && matches!(
                    event,
                    TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    }
                )
            {
                window::show(tray.app_handle());
            }
        })
        .on_menu_event(|app, event| click(app, event.id.as_ref()))
        .build(app)?;
    let app = app.clone();
    thread::spawn(move || {
        let mut previous = None;
        loop {
            thread::sleep(Duration::from_secs(3));
            let state = app.state::<Desktop>();
            if state.done.load(Ordering::SeqCst) {
                break;
            }
            if state.saving.load(Ordering::SeqCst) {
                continue;
            }
            let reply = {
                let Ok(mut service) = state.service.try_lock() else {
                    continue;
                };
                let Some(service) = service.as_mut() else {
                    continue;
                };
                service.status()
            };
            let Ok(msg) = reply else {
                let _ = pause.set_enabled(false);
                let _ = status.set_text("本机服务连接中断，请核对工作区");
                continue;
            };
            let _ = pause.set_enabled(msg["configured"] == true && msg["paused"] == false);
            let label = if msg["pressure"] == true {
                "资源紧张 · "
            } else if msg["paused"] == true {
                "暂停派发 · "
            } else {
                ""
            };
            let text = if msg["configured"] == true {
                format!(
                    "{label}{} 运行 · {} 排队 · {} 异常",
                    msg["running"], msg["queued"], msg["failed"]
                )
            } else {
                "本机服务已连接".to_owned()
            };
            let _ = status.set_text(&text);
            if let Some(failed) = msg["failed"].as_u64() {
                if previous.is_some_and(|n| failed > n) && notify.is_checked().unwrap_or(false) {
                    let _ = app
                        .notification()
                        .builder()
                        .title("Vibe Engineering CE")
                        .body("有作业未完成，请打开本机作业核对。")
                        .show();
                }
                previous = Some(failed);
            }
            if let Some(w) = app.get_webview_window("main") {
                let _=w.eval(r#"(() => {
                    const v=window.VE
                    if (!v?.s) return
                    if (!window.__veOriginalWorkspace && v.session?.workspace) Object.defineProperty(window,'__veOriginalWorkspace',{value:v.session.workspace})
                    const db=v.db(), system=db.systems.find(s=>s[0]===db.index)
                    document.title=system ? system[2]+'  ·  Vibe Engineering CE' : 'Vibe Engineering CE'
                })()"#);
            }
        }
    });
    Ok(())
}

fn click(app: &AppHandle, id: &str) {
    let state = app.state::<Desktop>();
    if state.saving.load(Ordering::SeqCst) || state.done.load(Ordering::SeqCst) {
        return;
    }
    match id {
        "notify" => return,
        "quit" => return request_exit(app),
        "update" => return update::check(app, false),
        "tools" | "workspace" | "assistant" => {
            let target = match id {
                "tools" => state.options.tools.clone(),
                "assistant" => match &state.options.agent_home {
                    Some(dir) => dir.clone(),
                    None => return,
                },
                _ => state.options.workspace.clone(),
            };
            let app = app.clone();
            thread::spawn(move || {
                let opener = if cfg!(windows) {
                    "explorer.exe"
                } else {
                    "/usr/bin/open"
                };
                if std::fs::create_dir_all(&target)
                    .and_then(|_| std::process::Command::new(opener).arg(&target).spawn())
                    .is_err()
                {
                    notice(&app, "无法打开目录，请核对本机访问权限。");
                }
            });
            return;
        }
        _ => {}
    }
    window::show(app);
    let Some(w) = app.get_webview_window("main") else {
        return;
    };
    let js = match id {
        "jobs" => "if (!VE.jobsShown) VE.jobs()",
        "setup" => "VE.actions.setup()",
        "pause" => {
            r#"(async()=>{
            const s=VE.scheduler, v=await s?.refresh()
            if(!v) throw Error()
            if(!v.paused) await s.apply({token:v.token,paused:true,max_running:v.max_running})
            VE.toast('已暂停派发，运行中的任务不受影响。')
        })().catch(()=>VE.toast('未确认暂停，请在本机作业中检查。'))"#
        }
        _ => return,
    };
    let _ = w.eval(format!(
        "if(window.VE?.s){{if(document.querySelector('dialog[open]')) VE.toast('请先处理当前对话框。');else{{{js}}}}}"
    ));
}

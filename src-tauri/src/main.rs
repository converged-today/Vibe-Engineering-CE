#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod service;
mod tray;
mod update;
mod window;

use rfd::{MessageButtons, MessageDialog, MessageDialogResult};
use service::{Options, Service};
use std::{
    sync::{
        atomic::{AtomicBool, AtomicUsize, Ordering},
        Mutex,
    },
    thread,
    time::Duration,
};
use tauri::{AppHandle, Manager, RunEvent};

#[derive(Debug)]
struct Probe(tempfile::TempDir);

struct Desktop {
    service: Mutex<Option<Service>>,
    options: Options,
    saving: AtomicBool,
    downloads: AtomicUsize,
    done: AtomicBool,
    checking: AtomicBool,
    probe: Option<Probe>,
}

fn notice(_app: &AppHandle, message: &str) {
    MessageDialog::new()
        .set_title("Vibe Engineering CE")
        .set_description(message)
        .show();
}

fn confirm(_app: &AppHandle, message: &str, action: &str) -> bool {
    let result = MessageDialog::new()
        .set_title("Vibe Engineering CE")
        .set_description(message)
        .set_buttons(MessageButtons::OkCancelCustom(action.into(), "返回".into()))
        .show();
    result == MessageDialogResult::Custom(action.into()) || result == MessageDialogResult::Ok
}

fn request_exit(app: &AppHandle) {
    let app = app.clone();
    thread::spawn(move || shutdown(&app, None));
}

fn shutdown(app: &AppHandle, update: Option<(tauri_plugin_updater::Update, Vec<u8>)>) {
    let Some(state) = app.try_state::<Desktop>() else {
        return;
    };
    if state.done.load(Ordering::SeqCst) || state.saving.swap(true, Ordering::SeqCst) {
        return;
    }
    window::show(app);
    let result = (|| -> Result<bool, String> {
        let Some(w) = app.get_webview_window("main") else {
            return Err("工作台正在准备，请稍后重试。".into());
        };
        let mut guard = state.service.lock().map_err(|_| "服务状态未核实。")?;
        let svc = guard.as_mut().ok_or("本机服务正在启动。")?;
        if state.downloads.load(Ordering::SeqCst) > 0 {
            return Err("文件正在导出，请等待完成。".into());
        }
        if svc.stopped() {
            if update.is_some() {
                return Err("服务已停止，未安装更新。".into());
            }
            return Ok(confirm(
                app,
                "本机服务已停止。未保存的草稿将丢失，确认只关闭窗口？",
                "仅关闭窗口",
            ));
        }
        if svc.status()?["active"] == true {
            return Err("仍有作业或写入未结束。关窗可让作业继续，请稍后再退出。".into());
        }
        if update.is_none()
            && !confirm(
                app,
                "保存工程并退出？请先处理未应用的表单及仅本次会话保留的草稿。",
                "保存并退出",
            )
        {
            return Ok(false);
        }
        if window::eval(
            &w,
            "Boolean(!window.VE?.s && document.querySelector('#shell>[role=alert]'))",
        )? == true
        {
            if update.is_some() || !confirm(app, "工程未能打开，确认退出空闲服务？", "退出")
            {
                return Ok(false);
            }
        } else {
            window::save(&w)?;
        }
        svc.quit()?;
        Ok(true)
    })();
    match result {
        Ok(true) => {
            state.done.store(true, Ordering::SeqCst);
            if let Some((version, bytes)) = update {
                update::install(app, version, bytes);
            } else {
                app.exit(0);
            }
        }
        other => {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w
                    .eval("if(document.body&&!window.VE?.switchingSystem)document.body.inert=false;window.__veSaveAttempt=null");
            }
            if let Err(message) = other {
                notice(app, &message);
            }
            state.saving.store(false, Ordering::SeqCst);
        }
    }
}

// 安装包验收复用生产窗口和同一退出保护。测试从不使用已有工程或登录配置。
fn probe(app: &AppHandle, w: &tauri::WebviewWindow) -> Result<(), String> {
    let state = app.state::<Desktop>();
    let welcome = "Boolean(window.__VE_TAURI__ && VE.session.desktop && document.querySelector('[data-workbench-setup]'))";
    if window::eval(w, welcome)? != true {
        return Err("缺少首启引导。".into());
    }
    w.eval("VE.actions.quickProject()")
        .map_err(|_| "首启操作失败。")?;
    if window::save(w).is_ok() {
        return Err("未阻止表单退出。".into());
    }
    w.eval(
        r#"(() => {
        const f=document.querySelector('[data-quick-project]')
        f.elements.project.value='桌面验收'
        f.elements.system.value='独立空白系统'
        f.requestSubmit()
    })()"#,
    )
    .map_err(|_| "新建系统失败。")?;
    let deadline = std::time::Instant::now() + Duration::from_secs(20);
    loop {
        thread::sleep(Duration::from_millis(200));
        if window::eval(
            w,
            "Boolean(!VE.isExample() && document.querySelector('.ve-setup-saved'))",
        )? == true
        {
            break;
        }
        if std::time::Instant::now() > deadline {
            return Err("未收到空白工程保存回执。".into());
        }
    }
    w.eval("VE.close()").map_err(|_| "配置窗口异常。")?;
    w.hide().map_err(|_| "收起失败。")?;
    window::show(app);
    if !w.is_visible().unwrap_or(false) {
        return Err("唤回失败。".into());
    }
    let clean = "document.documentElement.classList.contains('ve-desktop') && !VE.isExample()
        && VE.s.runs.length===0 && getComputedStyle(document.body).fontFamily.includes('Inter')";
    if window::eval(w, clean)? != true {
        return Err("桌面字体或空白工程检查失败。".into());
    }
    if std::env::var_os("VE_TAURI_TEST_KIT").is_some() {
        if window::eval(w, "VE.session.hasKit")? != true {
            return Err("未找到经核验的 SolidCraft。".into());
        }
        w.eval(
            "void VE.openBracket({length:200,width:120,thickness:10,diameter:12,
            inset:18,span:150,rib:8,height:20,spacing:50},()=>true)",
        )
        .map_err(|_| "无法打开原生编辑器。")?;
        let timeout = std::time::Instant::now() + Duration::from_secs(60);
        loop {
            thread::sleep(Duration::from_millis(300));
            let result = window::eval(
                w,
                r#"(() => {
                const status=document.querySelector('[data-param-status]')?.innerText || ''
                const facts=document.querySelector('[data-param-facts]')?.innerText || ''
                if(status.includes('R01') && facts.includes('283476.106579') && facts.includes('7 个特征')) return 'saved'
                document.querySelector('[data-save-design]:enabled')?.click()
                return status
            })()"#,
            ).map_err(|msg|format!("SolidCraft 建模期间{msg}"))?;
            if result == "saved" {
                break;
            }
            if std::time::Instant::now() > timeout {
                return Err(format!("支架建模未通过。{result}"));
            }
        }
        w.eval("VE.close()").map_err(|_| "未关闭原生设计。")?;
        println!("PASS · SolidCraft 原生建模、7 个特征、体积 283476.106579 mm³、保存 R01");
    }
    w.eval(r#"void (async()=>{
       const headers={'X-VE-Workspace':VE.session.workspace,'Content-Type':'application/json'}
       const resp=await fetch('/api/personal/docs/pdf',{method:'POST',headers,body:JSON.stringify({title:'离线测试',body:'报告 100 mm'})})
       const blob=await resp.blob()
       window.__probePDF=resp.ok && await blob.slice(0,5).text()==='%PDF-'
       if (window.__probePDF) {
           const a=document.createElement('a')
           a.download='桌面报告.pdf'
           a.href=URL.createObjectURL(blob)
           document.body.append(a)
           a.click()
           a.remove()
       }
    })().catch(()=>window.__probePDF=false)"#).map_err(|_|"无法请求中文 PDF。")?;
    for _ in 0..130 {
        thread::sleep(Duration::from_millis(200));
        if window::eval(w, "typeof window.__probePDF==='boolean'")? == true {
            break;
        }
    }
    if window::eval(w, "window.__probePDF===true")? != true {
        return Err("随包解释器无法导出中文 PDF。".into());
    }
    let root = state.probe.as_ref().ok_or("缺少测试目录。")?.0.path();
    let download = root.join("桌面报告.pdf");
    for _ in 0..100 {
        if download.is_file() && state.downloads.load(Ordering::SeqCst) == 0 {
            break;
        }
        thread::sleep(Duration::from_millis(100));
    }
    if state.downloads.load(Ordering::SeqCst) != 0
        || !std::fs::read(download).is_ok_and(|bytes| bytes.starts_with(b"%PDF-"))
    {
        return Err("下载目录未收到中文 PDF。".into());
    }
    window::save(w)?;
    let mut service = state.service.lock().map_err(|_| "服务状态异常。")?;
    let svc = service.as_mut().ok_or("本机服务未启动。")?;
    if svc.status()?["active"] != false {
        return Err("意外派发作业。".into());
    }
    svc.quit()?;
    if !state.options.workspace.join("project.vibe").is_file() {
        return Err("工程未落盘。".into());
    }
    println!("PASS · Tauri 首启、表单保护、中文空白工程、收起唤回、桌面字体、中文 PDF、无派发、保存和退出");
    Ok(())
}

fn boot(app: &AppHandle) -> Result<(), String> {
    let state = app.state::<Desktop>();
    let runtime = app
        .path()
        .resource_dir()
        .map_err(|_| "未找到应用资源。")?
        .join("runtime");
    let service = Service::start(&runtime, &state.options)?;
    let port = service.port;
    *state.service.lock().map_err(|_| "本机服务状态异常。")? = Some(service);
    let w = window::open(app, port)?;
    window::show(app);
    if state.probe.is_some() {
        window::ready(&w)?;
        return probe(app, &w);
    }
    if let Err(reason) = window::ready(&w) {
        notice(app, &reason);
        return Ok(());
    }
    update::check(app, true);
    Ok(())
}

fn start(app: &AppHandle, probe: Option<Probe>) -> Result<(), String> {
    let root = if let Some(ref test) = probe {
        test.0.path().to_owned()
    } else {
        app.path()
            .app_local_data_dir()
            .map_err(|_| "未找到当前用户的数据目录。")?
    };
    let args = if probe.is_some() {
        vec![
            "--port".into(),
            "0".into(),
            "--agent-home".into(),
            root.join("assistant").into_os_string(),
        ]
    } else {
        std::env::args_os().skip(1).collect()
    };
    let mut options = Options::parse(&root, args)?;
    if probe.is_some() {
        if let Some(kit) = std::env::var_os("VE_TAURI_TEST_KIT") {
            let path = std::path::absolute(kit).map_err(|_| "测试目录路径无效。")?;
            options
                .other
                .extend(["--personal-kit".into(), path.into_os_string()]);
        }
    }
    app.manage(Desktop {
        service: Mutex::new(None),
        options,
        probe,
        downloads: AtomicUsize::new(0),
        saving: AtomicBool::new(false),
        done: AtomicBool::new(false),
        checking: AtomicBool::new(false),
    });
    tray::install(app).map_err(|_| "无法创建系统托盘，请检查桌面环境。")?;
    boot(app)
}

fn main() {
    let testing = std::env::args_os()
        .skip(1)
        .eq([std::ffi::OsString::from("--self-test")]);
    let mut builder = tauri::Builder::default();
    if !testing {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, args, _| {
            window::show(app);
            if args.iter().any(|arg| arg.starts_with("--")) {
                let app = app.clone();
                thread::spawn(move || {
                    notice(
                        &app,
                        "工作台已在运行，本次启动参数未生效。如需更换工程或工具，请先保存并退出。",
                    )
                });
            }
        }));
    }
    if let Some(key) = update::KEY {
        builder = builder.plugin(tauri_plugin_updater::Builder::new().pubkey(key).build());
    }
    let app = builder
        .plugin(tauri_plugin_notification::init())
        .setup(move |app| {
            let handle = app.handle().clone();
            let probe = if testing {
                Some(Probe(
                    tempfile::Builder::new().prefix("ve-桌面验收 ").tempdir()?,
                ))
            } else {
                None
            };
            thread::spawn(move || {
                let result = start(&handle, probe);
                let code = i32::from(result.is_err());
                if let Err(msg) = result {
                    if testing {
                        eprintln!("FAIL · {msg}");
                    } else {
                        notice(&handle, &msg);
                    }
                } else if !testing {
                    return;
                }
                if let Some(state) = handle.try_state::<Desktop>() {
                    state.done.store(true, Ordering::SeqCst);
                    if let Ok(mut lock) = state.service.lock() {
                        if let Some(service) = lock.as_mut() {
                            if !service.stopped() {
                                let _ = service.quit();
                            }
                        }
                    }
                    if let Some(test) = &state.probe {
                        let _ = std::fs::remove_dir_all(test.0.path());
                    }
                }
                handle.exit(code);
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("桌面应用初始化失败");
    app.run(|app, event| match event {
        RunEvent::ExitRequested {
            api, code: None, ..
        } => {
            if app
                .try_state::<Desktop>()
                .is_some_and(|s| !s.done.load(Ordering::SeqCst))
            {
                api.prevent_exit();
                request_exit(app);
            }
        }
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } => window::show(app),
        _ => {}
    });
}

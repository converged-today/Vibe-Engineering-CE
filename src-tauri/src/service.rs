// 第 05、09 章。进程控制只走私有管道，WebView 不接收命令、令牌或程序路径。
use serde_json::{json, Value};
use std::{
    ffi::OsString,
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::{Child, ChildStdin, Command, Stdio},
    sync::mpsc::{self, Receiver},
    thread,
    time::{Duration, Instant},
};

#[cfg(target_os = "windows")]
const PYTHON: &str = "python/python.exe";
#[cfg(not(target_os = "windows"))]
const PYTHON: &str = "python/bin/python3.12";

pub struct Options {
    pub tools: PathBuf,
    pub workspace: PathBuf,
    pub agent_home: Option<PathBuf>,
    pub other: Vec<OsString>,
    pub port: u16,
}

impl Options {
    pub fn parse(root: &Path, args: Vec<OsString>) -> Result<Self, String> {
        // 固定本机端口保证同一资料库能重用 WebView 的本地存储。冲突时报错，不借用旧服务。
        let mut config = Self {
            workspace: root.join("workspace"),
            tools: root.join("tools"),
            agent_home: None,
            port: 18766,
            other: Vec::new(),
        };
        let mut seen = std::collections::HashSet::new();
        let mut values = args.into_iter();
        while let Some(flag) = values.next() {
            if flag.to_string_lossy().starts_with("-psn_") {
                continue;
            }
            if !seen.insert(flag.clone()) {
                return Err("启动参数重复。".into());
            }
            let val = values.next().ok_or("启动参数缺少值。")?;
            let path = || {
                if val.is_empty() || val.to_string_lossy().starts_with("--") {
                    return Err("工具和工程目录不能为空。");
                }
                std::path::absolute(&val).map_err(|_| "无法读取启动目录。")
            };
            match flag.to_str() {
                Some("--workspace") => config.workspace = path()?,
                Some("--tools") => config.tools = path()?,
                Some("--port") => {
                    config.port = val
                        .to_string_lossy()
                        .parse()
                        .map_err(|_| "端口应为 0 至 65535。")?;
                }
                Some("--agent-home") => config.agent_home = Some(path()?),
                Some("--ccx" | "--personal-kit" | "--gmsh-env") => {
                    config.other.extend([flag, path()?.into_os_string()]);
                }
                _ => return Err("无法识别桌面参数，请检查启动方式。".into()),
            }
        }
        // 自定义工程沿用旧服务按工作区隔离的助手目录，避免迁移时意外共享授权。
        if config.agent_home.is_none() && config.workspace == root.join("workspace") {
            config.agent_home = Some(root.join("assistant"));
        }
        Ok(config)
    }
}

pub struct Service {
    child: Child,
    stdin: ChildStdin,
    replies: Receiver<Value>,
    usable: bool,
    pub port: u16,
}

impl Service {
    pub fn start(runtime: &Path, options: &Options) -> Result<Self, String> {
        let mut command = Command::new(runtime.join(PYTHON));
        #[cfg(target_os = "windows")]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000); // CREATE_NO_WINDOW
        }
        let mut child = command
            .current_dir(runtime)
            .args(["-I", "-B", "-X", "utf8"])
            .arg(runtime.join("scripts/tauri_service.py"))
            .arg("--web-dist")
            .arg(runtime.join("web"))
            .arg("--workspace")
            .arg(&options.workspace)
            .arg("--tools")
            .arg(&options.tools)
            .arg("--port")
            .arg(options.port.to_string())
            .args(
                options
                    .agent_home
                    .iter()
                    .flat_map(|dir| [std::ffi::OsStr::new("--agent-home"), dir.as_os_str()]),
            )
            .args(&options.other)
            .env_remove("TAURI_SIGNING_PRIVATE_KEY")
            .env_remove("TAURI_SIGNING_PRIVATE_KEY_PASSWORD")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| "无法启动随应用安装的 Python 服务，请检查安装完整性与运行权限。")?;
        let stdin = child.stdin.take().ok_or("无法打开服务控制管道。")?;
        let stdout = child.stdout.take().ok_or("无法读取服务状态。")?;
        let (tx, replies) = mpsc::sync_channel(1);
        thread::spawn(move || {
            let mut reader = BufReader::new(stdout);
            loop {
                let mut line = Vec::new();
                if (&mut reader)
                    .take(8192)
                    .read_until(b'\n', &mut line)
                    .is_err()
                    || line.last() != Some(&b'\n')
                {
                    break;
                }
                let Ok(response) = serde_json::from_slice(&line) else {
                    break;
                };
                if tx.send(response).is_err() {
                    break;
                }
            }
        });
        let mut service = Self {
            child,
            stdin,
            replies,
            usable: true,
            port: 0,
        };
        let response = service.read(100)?;
        let port = response["port"]
            .as_u64()
            .and_then(|v| u16::try_from(v).ok())
            .filter(|v| *v != 0 && (options.port == 0 || *v == options.port))
            .ok_or("未能核实本机服务端口。")?;
        if response["ready"] != true {
            return Err("本机服务未就绪。".into());
        }
        service.port = port;
        Ok(service)
    }

    fn read(&mut self, timeout: u64) -> Result<Value, String> {
        let msg = self
            .replies
            .recv_timeout(Duration::from_secs(timeout))
            .map_err(|_| {
                self.usable = false;
                "未收到本机服务回执，请检查安装和工作区。"
            })?;
        if let Some(err) = msg["error"].as_str() {
            return Err(err.to_owned());
        }
        Ok(msg)
    }
    fn call(&mut self, op: &str) -> Result<Value, String> {
        if !self.usable {
            // 同时只有一条在途指令，先丢弃迟到的旧回执，不能拿它回答下一条。
            self.replies
                .try_recv()
                .map_err(|_| "服务状态未核实，请保留当前草稿。")?;
            self.usable = true;
        }
        writeln!(self.stdin, "{}", json!({"op":op})).map_err(|_| "本机服务连接中断。")?;
        self.read(30)
    }
    pub fn status(&mut self) -> Result<Value, String> {
        let msg = self.call("status")?;
        if !msg["active"].is_boolean() || !msg["running"].is_u64() || !msg["queued"].is_u64() {
            return Err("本机作业状态不完整。".into());
        }
        Ok(msg)
    }
    pub fn quit(&mut self) -> Result<(), String> {
        if self.call("quit")?["closed"] != true {
            return Err("本机服务未确认退出。".into());
        }
        let end = Instant::now() + Duration::from_secs(12);
        while Instant::now() < end {
            if self.stopped() {
                return Ok(());
            }
            thread::sleep(Duration::from_millis(50));
        }
        Err("本机服务仍在结束运行，请稍后重试。".into())
    }
    pub fn stopped(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(Some(_)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn opts(args: &[&str]) -> Result<Options, String> {
        Options::parse(
            Path::new("store"),
            args.iter().map(OsString::from).collect(),
        )
    }
    #[test]
    fn app_data_without_shell() {
        let opt = opts(&["--workspace", "测试 目录", "--port", "0"]).unwrap();
        assert!(opt.workspace.ends_with("测试 目录"));
        assert!(opt.agent_home.is_none());
        assert!(opts(&[])
            .unwrap()
            .agent_home
            .unwrap()
            .ends_with("assistant"));
        assert!(opts(&["--agent-home", "助手"])
            .unwrap()
            .agent_home
            .unwrap()
            .ends_with("助手"));
        assert_eq!(opt.port, 0);
        assert!(opts(&["--port", "99999"]).is_err());
        assert!(opts(&["--workspace", "--tools"]).is_err());
        assert!(opts(&["--python", "other"]).is_err());
        assert!(opts(&["--web-dist", "other"]).is_err());
        assert!(opts(&["--tools", "a", "--tools", "b"]).is_err());
    }
}

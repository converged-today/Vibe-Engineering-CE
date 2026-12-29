; PyMuPDF uses the x64 C++ runtime. Never install extra software silently.
!macro NSIS_HOOK_POSTINSTALL
  IfSilent ve_pdf_done
  StrCmp $PassiveMode 1 ve_pdf_done
  IfFileExists "$WINDIR\Sysnative\msvcp140.dll" ve_pdf_done
  StrCmp $LANGUAGE 2052 ve_pdf_zh
  MessageBox MB_YESNO|MB_ICONINFORMATION "PDF tools require the Microsoft Visual C++ v14 x64 runtime. Open the Microsoft download page?" IDYES ve_pdf_link IDNO ve_pdf_done
  ve_pdf_zh:
  MessageBox MB_YESNO|MB_ICONINFORMATION "PDF 功能需要 Microsoft Visual C++ v14 x64 运行库。是否打开微软官方下载页？可稍后安装，其他功能仍可使用。" IDYES ve_pdf_link IDNO ve_pdf_done
  ve_pdf_link:
  ExecShell "open" "https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist?view=msvc-170"
  ve_pdf_done:
!macroend

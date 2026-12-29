// Tauri 的 confirm 可能返回 Promise，WKWebView 也不一定提供 prompt。
// 独立对话框可叠在材料库、算例等现有弹窗上，不替换它们的内容。
export function askUser(owner,message,input=false) {
  if (!window.__VE_TAURI__) {
    return input?window.prompt(message):window.confirm(message)===true
  }
  const cancel=input?null:false
  if (!owner.isConnected || document.querySelector('.ve-question')) return cancel
  const parent=document.querySelector('#vedlg[open] .ve-dbody')
  const dialog=document.createElement('dialog')
  dialog.className='ve-question'
  dialog.setAttribute('aria-labelledby','ve-question-title')
  dialog.innerHTML=`<div class="ve-dtitle" id="ve-question-title">${input?'命名选集':'确认操作'}</div>
    <form class="ve-dbody"><div id="ve-question-text"></div>
      ${input?'<input type="text" aria-labelledby="ve-question-text" autofocus>':''}
      <div class="ve-act"><button type="button" class="btn" data-cancel>取消</button>
      <button type="submit" class="btn ve-blue">确定</button></div></form>`
  dialog.setAttribute('aria-describedby','ve-question-text')
  dialog.querySelector('#ve-question-text').textContent=message
  document.body.append(dialog)
  return new Promise(resolve=>{
    const finish=answer=>{
      if (!dialog.isConnected) return
      dialog.close()
      dialog.remove()
      resolve(owner.isConnected && parent===document.querySelector('#vedlg[open] .ve-dbody')?answer:cancel)
    }
    dialog.oncancel=e=>{e.preventDefault();finish(cancel)}
    dialog.onclose=()=>finish(cancel)
    dialog.querySelector('[data-cancel]').onclick=()=>finish(cancel)
    dialog.querySelector('form').onsubmit=e=>{
      e.preventDefault()
      if (dialog.open) finish(input?dialog.querySelector('input').value:true)
    }
    try {dialog.showModal()} catch {finish(cancel)}
  })
}

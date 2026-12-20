// Trial workspace
(function(){const V=window.VE;Object.assign(V.actions,{vtSwitch:x=>V.vt.select(...x.split(':')),vtHistory:id=>V.vt.history?.(id),vtPick:id=>V.vt.pick?.(id),vtNew:id=>V.vt.newTrial?.(id),vtCompare:id=>V.vt.compare?.(id),vtReset:()=>V.vt.reset(),vtResume:id=>V.vt.resume?.(id)})})();

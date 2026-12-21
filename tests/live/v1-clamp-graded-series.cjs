'use strict'
require('./v1-closure.cjs')('clamp',[1.6,1.5,1.4],true).catch(error=>{console.error(error);process.exitCode=1})

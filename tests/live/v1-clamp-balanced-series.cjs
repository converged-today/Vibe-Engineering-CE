'use strict'
require('./v1-closure.cjs')('clamp',[2,1.8,1.6],false,'balanced').catch(error=>{console.error(error);process.exitCode=1})

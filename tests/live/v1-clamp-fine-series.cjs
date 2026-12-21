'use strict'
require('./v1-closure.cjs')('clamp',[1.4,1.3,1.2],false,'fine').catch(error=>{console.error(error);process.exitCode=1})

'use strict'
require('./v1-closure.cjs')('clamp').catch(error=>{console.error(error);process.exitCode=1})

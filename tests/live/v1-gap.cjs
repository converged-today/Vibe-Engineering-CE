'use strict'
require('./v1-closure.cjs')('gap').catch(error=>{console.error(error);process.exitCode=1})

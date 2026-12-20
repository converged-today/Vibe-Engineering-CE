'use strict'
require('./v1-coupled.cjs')('multifriction').catch(e=>{console.error(e);process.exitCode=1})

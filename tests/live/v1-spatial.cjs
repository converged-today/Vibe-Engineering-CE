'use strict'
require('./v1-coupled.cjs')('spatial').catch(e=>{console.error(e);process.exitCode=1})

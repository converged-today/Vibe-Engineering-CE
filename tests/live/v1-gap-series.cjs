'use strict'
const sizes=(process.env.VE_V1_GAP_SIZES||'1.21,1.01,0.87').split(',').map(Number)
require('node:assert/strict').ok(sizes.length===3&&sizes.every((h,i)=>h>0&&(!i||h<sizes[i-1])))
require('./v1-closure.cjs')('gap',sizes).catch(error=>{console.error(error);process.exitCode=1})

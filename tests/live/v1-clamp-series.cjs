'use strict'
const sizes=(process.env.VE_V1_CLAMP_SIZES||'1.8,1.7,1.6').split(',').map(Number)
require('node:assert/strict').ok(sizes.length===3&&sizes.every((h,i)=>h>0&&(!i||h<sizes[i-1])))
require('./v1-closure.cjs')('clamp',sizes).catch(error=>{console.error(error);process.exitCode=1})

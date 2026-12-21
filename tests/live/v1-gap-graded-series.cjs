'use strict'
// 固定首轮反例，不随试验结果更换档位。
require('./v1-closure.cjs')('gap',[1.2,1.0,0.8],true).catch(error=>{console.error(error);process.exitCode=1})

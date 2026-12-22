// SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
//
// SPDX-License-Identifier: MIT
const {chromium}=require('playwright');(async()=>{const b=await chromium.launch({args:['--remote-debugging-port=9333']});
await b.newContext({viewport:{width:1440,height:900},acceptDownloads:true});setInterval(()=>{},1e6)})()

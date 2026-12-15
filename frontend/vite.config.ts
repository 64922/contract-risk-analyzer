import {defineConfig} from 'vite'
import tailwind from '@tailwindcss/vite'

export default defineConfig({
 plugins:[tailwind()],
 base:'./',
 server:{
  host:'127.0.0.1',
  strictPort:true,
  // 保留浏览器请求的主机名，便于服务端完成同源校验。
  proxy:{'/api':{target:'http://127.0.0.1:8765',changeOrigin:false}},
 },
 preview:{host:'127.0.0.1',strictPort:true},
})

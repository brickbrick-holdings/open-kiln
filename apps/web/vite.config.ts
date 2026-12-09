import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
export default defineConfig(({mode})=>{const env=loadEnv(mode,'../..','');return {plugins:[react(),tailwindcss()],server:{port:5173,strictPort:true,proxy:{'/api':{target:env.OPEN_KILN_API_URL||'http://127.0.0.1:8000',changeOrigin:true}}},clearScreen:false,envPrefix:['VITE_','TAURI_ENV_'],build:{target:'es2022'}};});

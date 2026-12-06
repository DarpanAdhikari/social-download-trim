import React from 'react'
import { createRoot } from 'react-dom/client'
import { AppWithSettings } from './App'
import './style.css'
import './app.css'
import './preview.css'

createRoot(document.getElementById('root')!).render(<React.StrictMode><AppWithSettings /></React.StrictMode>)

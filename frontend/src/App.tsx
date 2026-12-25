import { Route, Routes } from "react-router-dom";
import HomePage from "./pages/HomePage";
import ChatPage from "./pages/ChatPage";
import OpsConsole from "./pages/OpsConsole";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/chat/:token" element={<ChatPage />} />
      <Route path="/ops" element={<OpsConsole />} />
      <Route path="*" element={<HomePage />} />
    </Routes>
  );
}

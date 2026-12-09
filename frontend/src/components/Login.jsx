import React, { useState } from 'react';
import axios from 'axios';
import { Lock } from 'lucide-react';

const Login = ({ onLogin, apiUrl }) => {
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError('');
        setLoading(true);

        try {
            // Use relative path to avoid CORS issues if proxy is set up, or absolute if not
            // Assuming API_URL is handled in App.jsx or we use relative path here
            const response = await axios.post(`${apiUrl}/login`, { username, password });
            onLogin(response.data.token);
        } catch (err) {
            console.error("Login error:", err);
            setError('Credenciales incorrectas. Inténtalo de nuevo.');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="w-full max-w-md mx-auto bg-white p-8 rounded-2xl shadow-lg border border-slate-100">
            <div className="flex flex-col items-center mb-6">
                <div className="p-3 rounded-full bg-indigo-50 text-indigo-600 mb-4">
                    <Lock size={32} />
                </div>
                <h2 className="text-2xl font-bold text-slate-800">Acceso Restringido</h2>
                <p className="text-slate-500 text-center mt-2">
                    Es necesario iniciar sesión para utilizar la aplicación.
                </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
                <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">Usuario</label>
                    <input
                        type="text"
                        value={username}
                        onChange={(e) => setUsername(e.target.value)}
                        className="w-full px-4 py-2 rounded-lg border border-slate-300 focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none transition-all"
                        placeholder="Introduce tu usuario"
                        required
                    />
                </div>
                <div>
                    <label className="block text-sm font-medium text-slate-700 mb-1">Contraseña</label>
                    <input
                        type="password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className="w-full px-4 py-2 rounded-lg border border-slate-300 focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500 outline-none transition-all"
                        placeholder="Introduce tu contraseña"
                        required
                    />
                </div>

                {error && (
                    <div className="p-3 rounded-lg bg-red-50 text-red-600 text-sm text-center">
                        {error}
                    </div>
                )}

                <button
                    type="submit"
                    disabled={loading}
                    className="w-full py-3 px-4 bg-[#1975ba] hover:bg-[#145d96] text-white rounded-lg font-semibold shadow-md transition-all hover:scale-[1.02] disabled:opacity-70 disabled:cursor-not-allowed"
                >
                    {loading ? 'Verificando...' : 'Iniciar Sesión'}
                </button>
            </form>
        </div>
    );
};

export default Login;

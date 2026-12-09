import React from 'react';

const Header = () => {
  return (
    <header
      className="w-full bg-white"
      style={{
        boxShadow: '0px 4px 8px 1px #1975ba40',
        padding: '35px 0',
        fontFamily: "'Times New Roman', Times, serif"
      }}
    >
      <div className="container mx-auto px-4">
        <div className="flex flex-row items-center justify-between">

          {/* Left Logos: UAM & UNED */}
          <div className="flex items-center gap-4">
            <a href="https://www.lllf.uam.es/wordpress/gresel//" target="_blank" rel="noopener noreferrer">
              {/* User requested size similar to UNED (~100px), reference had 200px but user complained */}
              <img src={`${import.meta.env.BASE_URL}icons/GRESEL-logo.svg`} alt="GRESEL logo" style={{ height: '100px', width: 'auto' }} />
            </a>
          </div>

          {/* Center Text Removed */}
          <div className="flex items-center gap-4">
            <a href="http://www.lllf.uam.es/es/" target="_blank" rel="noopener noreferrer">
              <img src={`${import.meta.env.BASE_URL}icons/Uam_LLI.png`} alt="UAM LLI logo" style={{ height: '100px', width: 'auto' }} />
            </a>
            <a href="https://gresel-uned.hypotheses.org/gresel-uned" target="_blank" rel="noopener noreferrer">
              <img src={`${import.meta.env.BASE_URL}icons/logo_uned.jpg`} alt="UNED logo" style={{ height: '100px', width: 'auto' }} />
            </a>
          </div>

          {/* Right Logo: GRESEL & Legal Icons */}
          <div className="flex items-center gap-6">
            <img src={`${import.meta.env.BASE_URL}icons/Iconos_legales.png`} alt="Iconos legales" style={{ height: '50px', width: 'auto' }} />
          </div>

        </div>
      </div>
    </header>
  );
};

export default Header;

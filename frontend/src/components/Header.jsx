import "./Header.css";

export default function Header() {
  return (
    <header className="header">
      <h1 className="header-title">Know your rights as a renter.</h1>
      <p className="header-subtitle">
        Describe your situation in plain language. You’ll get a plain-language
        summary grounded in relevant California Civil Code sections, with links
        to the official statute text.
      </p>
      <p className="header-note">
        This tool provides legal information, not legal advice.
      </p>
    </header>
  );
}

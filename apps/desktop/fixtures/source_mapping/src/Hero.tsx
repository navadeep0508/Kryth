import styles from './Hero.module.css'

export function Hero() {
  return (
    <section className={styles.hero} id="hero">
      <h1 className={`${styles.title} responsive-title`} id="hero-title">
        Source mapping fixture
      </h1>
      <span className={styles.badge} id="hero-badge">
        CSS module
      </span>
      <NestedParts />
    </section>
  )
}

function NestedParts() {
  return (
    <p className="text-[13px] text-[#475467]" id="nested-copy">
      Nested <strong id="nested-strong">component</strong> text.
    </p>
  )
}

import React, { useState, useEffect } from 'react'
import { Row, Col, Card, Button, Typography, Spin, Alert } from 'antd'
import { publicApi, navigate, PublicCategory, PublicProduct } from '../../api/publicApi'
import PublicLayout, { COLORS } from './PublicLayout'
import { useSeo } from '../../hooks/useSeo'
import { stripHtml } from '../../utils/text'
import { getProductCode } from '../../config/productCodes'

const { Title, Text, Paragraph } = Typography

const WHY_POINTS: { title: string; description: string }[] = [
  {
    title: 'OEM / ODM Capability',
    description:
      'From concept and drawings to prototyping, production, and packaging — we build outdoor products to your specifications.',
  },
  {
    title: 'Curated product range',
    description:
      'A focused selection of practical camping and hiking products, chosen for everyday outdoor use.',
  },
  {
    title: 'Responsive sourcing support',
    description:
      'We work with buyers to understand their product needs and respond with suitable options.',
  },
  {
    title: 'Wholesale partnership focus',
    description:
      'Our showcase is built for retailers and distributors rather than individual retail shoppers.',
  },
]

// Target buyer profiles (Who We Serve). These describe the B2B customer types
// Nuotao aims to serve — NOT existing clients. No fabricated quotes, names,
// logos, case studies, or geographic attributions without a verifiable source.
const WHO_WE_SERVE: { title: string; description: string }[] = [
  {
    title: 'Outdoor Products Distributors',
    description:
      'Distributors building a reliable outdoor range and looking for a responsive OEM/ODM sourcing partner.',
  },
  {
    title: 'Camping Gear Wholesalers',
    description:
      'Wholesalers supplying camping and hiking retailers who need practical products at competitive pricing.',
  },
  {
    title: 'RV & Outdoor Retailers',
    description:
      'Retailers serving RV, camping, and outdoor customers who want dependable, everyday-use gear.',
  },
]

// OEM/ODM customization capabilities (structural — reflects sourcing coordination scope)
const OEM_CAPABILITIES: { title: string; description: string }[] = [
  { title: 'Logo Customization', description: 'Your brand logo applied to products and packaging.' },
  { title: 'Material Selection', description: 'Choose materials that fit your market and price point.' },
  { title: 'Color Customization', description: 'Product and packaging colors matched to your brand.' },
  { title: 'Size & Specification', description: 'Sizes and specifications adjusted to your requirements.' },
  { title: 'Custom Packaging', description: 'Packaging designed around your brand and retail needs.' },
  { title: 'Product Development', description: 'Support from concept and sampling through production.' },
]

const OEM_PROCESS: { step: string; label: string }[] = [
  { step: '01', label: 'Submit Your Idea' },
  { step: '02', label: 'Design & Sampling' },
  { step: '03', label: 'Sample Approval' },
  { step: '04', label: 'Bulk Production' },
]

// Curated outdoor photography for category tiles (Pexels, stable CDN — each ID
// verified returning HTTP 200). Assigned to categories by index so every category
// gets a real image without hardcoding per-slug entries (new categories wrap around).
const CATEGORY_IMAGES: string[] = [
  'https://images.pexels.com/photos/1266810/pexels-photo-1266810.jpeg?auto=compress&cs=tinysrgb&w=600', // tent camping
  'https://images.pexels.com/photos/1640777/pexels-photo-1640777.jpeg?auto=compress&cs=tinysrgb&w=600', // hiking
  'https://images.pexels.com/photos/672358/pexels-photo-672358.jpeg?auto=compress&cs=tinysrgb&w=600', // campfire
  'https://images.pexels.com/photos/2382681/pexels-photo-2382681.jpeg?auto=compress&cs=tinysrgb&w=600', // backpack
  'https://images.pexels.com/photos/1365425/pexels-photo-1365425.jpeg?auto=compress&cs=tinysrgb&w=600', // mountain
  'https://images.pexels.com/photos/1174775/pexels-photo-1174775.jpeg?auto=compress&cs=tinysrgb&w=600', // gear
  'https://images.pexels.com/photos/1838490/pexels-photo-1838490.jpeg?auto=compress&cs=tinysrgb&w=600', // trail
  'https://images.pexels.com/photos/1058959/pexels-photo-1058959.jpeg?auto=compress&cs=tinysrgb&w=600', // outdoor
  'https://images.pexels.com/photos/2632060/pexels-photo-2632060.jpeg?auto=compress&cs=tinysrgb&w=600', // camper
  'https://images.pexels.com/photos/1585385/pexels-photo-1585385.jpeg?auto=compress&cs=tinysrgb&w=600', // lake camp
  'https://images.pexels.com/photos/210243/pexels-photo-210243.jpeg?auto=compress&cs=tinysrgb&w=600', // forest
]

// Hero background carousel (Pexels, each ID verified HTTP 200 at w=1600).
// Rotated with a fade transition behind the slate gradient overlay.
const HERO_IMAGES: string[] = [
  'https://images.pexels.com/photos/1365425/pexels-photo-1365425.jpeg?auto=compress&cs=tinysrgb&w=1600', // mountain range
  'https://images.pexels.com/photos/1266810/pexels-photo-1266810.jpeg?auto=compress&cs=tinysrgb&w=1600', // tent camping
  'https://images.pexels.com/photos/1640777/pexels-photo-1640777.jpeg?auto=compress&cs=tinysrgb&w=1600', // hiker trail
]


export default function PublicHome() {
  const [categories, setCategories] = useState<PublicCategory[]>([])
  const [featured, setFeatured] = useState<PublicProduct[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [heroIndex, setHeroIndex] = useState(0)

  // Rotate the hero background image every 6 seconds (fade handled via CSS opacity).
  useEffect(() => {
    if (HERO_IMAGES.length <= 1) return
    const id = setInterval(() => {
      setHeroIndex((i) => (i + 1) % HERO_IMAGES.length)
    }, 6000)
    return () => clearInterval(id)
  }, [])

  useSeo(
    'Nuotao Outdoor — OEM/ODM Outdoor Gear Manufacturer & Wholesale Sourcing',
    'OEM/ODM camping and hiking gear for retailers, distributors, and brand owners. Browse the catalogue and request wholesale pricing.',
  )

  useEffect(() => {
    let cancelled = false
    const load = async () => {
      setLoading(true)
      setError(null)
      try {
        const [cats, prods] = await Promise.all([
          publicApi.getCategories(),
          publicApi.getProducts(1, 8),
        ])
        if (cancelled) return
        setCategories(cats)
        setFeatured(prods.items)
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load content')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <PublicLayout currentPath="/">
      {/* Hero — OEM/ODM manufacturer positioning (rotating photo carousel + slate overlay) */}
      <div style={{ position: 'relative', color: '#FFFFFF', padding: '96px 32px', overflow: 'hidden' }}>
        {/* Stacked background photos with fade transition */}
        {HERO_IMAGES.map((src, i) => (
          <div
            key={src}
            style={{
              position: 'absolute',
              inset: 0,
              backgroundImage: `url('${src}')`,
              backgroundSize: 'cover',
              backgroundPosition: 'center',
              opacity: i === heroIndex ? 1 : 0,
              transition: 'opacity 1s ease-in-out',
              zIndex: 0,
            }}
          />
        ))}
        {/* Slate gradient overlay for text legibility */}
        <div
          style={{
            position: 'absolute',
            inset: 0,
            backgroundImage: 'linear-gradient(90deg, rgba(31,41,51,0.94) 0%, rgba(47,62,78,0.86) 45%, rgba(47,62,78,0.42) 100%)',
            zIndex: 1,
          }}
        />
        <div style={{ position: 'relative', zIndex: 2, maxWidth: 1200, margin: '0 auto' }}>
          <Paragraph style={{ color: '#C3CFDA', fontSize: 14, letterSpacing: 1.5, marginBottom: 8, textTransform: 'uppercase' }}>
            Wholesale · OEM · ODM · Global Sourcing
          </Paragraph>
          <Title level={1} style={{ color: '#FFFFFF', marginBottom: 16, fontSize: 40 }}>
            Outdoor Gear Wholesale &amp; OEM/ODM Solutions
          </Title>
          <Paragraph style={{ color: '#DCE3EA', fontSize: 18, maxWidth: 680, marginBottom: 32 }}>
            Source practical outdoor equipment for your business. Explore wholesale products,
            private-label customization, and flexible sourcing solutions for global distributors
            and retailers.
          </Paragraph>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            <Button
              size="large"
              onClick={() => navigate('/request-a-quote')}
              style={{ background: COLORS.orange, borderColor: COLORS.orange, fontWeight: 600 }}
            >
              Request a Quote
            </Button>
            <Button
              size="large"
              onClick={() => navigate('/products')}
              style={{
                background: 'transparent',
                borderColor: '#FFFFFF',
                color: '#FFFFFF',
                fontWeight: 600,
              }}
            >
              Explore Products
            </Button>
          </div>
          <div style={{ marginTop: 28, fontSize: 13, color: '#C3CFDA', letterSpacing: 0.5 }}>
            Wholesale Supply &nbsp;|&nbsp; Private Label Options &nbsp;|&nbsp; Global Sourcing
          </div>
        </div>
      </div>

      <div style={{ maxWidth: 1200, margin: '0 auto', padding: '48px 32px' }}>
        {error && (
          <Alert
            message="Could not load content"
            description={error}
            type="warning"
            showIcon
            style={{ marginBottom: 24 }}
          />
        )}

        {loading ? (
          <div style={{ textAlign: 'center', padding: 60 }}>
            <Spin size="large" />
          </div>
        ) : (
          <>
            {/* Product categories — image tiles */}
            {categories.length > 0 && (
              <section style={{ marginBottom: 64 }}>
                <div style={{ marginBottom: 28 }}>
                  <div style={{ width: 48, height: 4, background: COLORS.orange, marginBottom: 16, borderRadius: 2 }} />
                  <Title level={2} style={{ color: COLORS.charcoal, margin: 0, marginBottom: 8 }}>
                    Product Categories
                  </Title>
                  <Paragraph style={{ color: COLORS.charcoal, fontSize: 16, maxWidth: 680, margin: 0 }}>
                    A focused range of practical camping and hiking gear, organized for fast
                    wholesale sourcing.
                  </Paragraph>
                </div>
                <Row gutter={[16, 16]}>
                  {categories.map((cat, idx) => {
                    const img = CATEGORY_IMAGES[idx % CATEGORY_IMAGES.length]
                    return (
                      <Col xs={24} sm={12} md={8} lg={6} key={cat.slug}>
                        <div
                          onClick={() => navigate(`/products?category=${encodeURIComponent(cat.slug)}`)}
                          style={{
                            position: 'relative',
                            height: 220,
                            borderRadius: 8,
                            overflow: 'hidden',
                            cursor: 'pointer',
                            backgroundImage: `linear-gradient(180deg, rgba(31,41,51,0.08) 0%, rgba(31,41,51,0.72) 100%), url('${img}')`,
                            backgroundSize: 'cover',
                            backgroundPosition: 'center',
                            transition: 'transform 0.3s ease, box-shadow 0.3s ease',
                          }}
                          onMouseEnter={(e) => {
                            e.currentTarget.style.transform = 'translateY(-4px)'
                            e.currentTarget.style.boxShadow = '0 12px 24px rgba(31,41,51,0.18)'
                          }}
                          onMouseLeave={(e) => {
                            e.currentTarget.style.transform = 'none'
                            e.currentTarget.style.boxShadow = 'none'
                          }}
                        >
                          <div
                            style={{
                              position: 'absolute',
                              left: 16,
                              right: 16,
                              bottom: 16,
                              color: '#FFFFFF',
                            }}
                          >
                            <Title level={4} style={{ color: '#FFFFFF', margin: 0, marginBottom: 4 }}>
                              {cat.name}
                            </Title>
                            <Text style={{ color: '#DCE3EA', fontSize: 13 }}>
                              {cat.product_count} product{cat.product_count === 1 ? '' : 's'}
                            </Text>
                          </div>
                        </div>
                      </Col>
                    )
                  })}
                </Row>
              </section>
            )}

            {/* Featured products — B2B procurement cards (no public pricing; guide to enquire) */}
            {featured.length > 0 && (
              <section style={{ marginBottom: 56 }}>
                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'space-between',
                    alignItems: 'baseline',
                    marginBottom: 24,
                  }}
                >
                  <Title level={2} style={{ color: COLORS.charcoal, margin: 0 }}>
                    Featured Products
                  </Title>
                  <span
                    onClick={() => navigate('/products')}
                    style={{ cursor: 'pointer', color: COLORS.forest, fontWeight: 600 }}
                  >
                    View all products
                  </span>
                </div>
                <Row gutter={[16, 16]}>
                  {featured.map((product) => {
                    const cleanDescription = product.description
                      ? stripHtml(product.description).slice(0, 90) + (stripHtml(product.description).length > 90 ? '…' : '')
                      : ''
                    const productCode = getProductCode(product.slug)
                    return (
                      <Col xs={24} sm={12} md={8} lg={6} key={product.slug}>
                        <Card
                          hoverable
                          onClick={() => navigate(`/products/${product.slug}`)}
                          style={{ height: '100%' }}
                          cover={
                            <div
                              style={{
                                height: 180,
                                background: '#ECECE5',
                                display: 'flex',
                                alignItems: 'center',
                                justifyContent: 'center',
                                overflow: 'hidden',
                              }}
                            >
                              {product.images && product.images.length > 0 ? (
                                <img
                                  src={product.images[0]}
                                  alt={product.title}
                                  style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                                />
                              ) : (
                                <Text type="secondary">No Image</Text>
                              )}
                            </div>
                          }
                        >
                          <Card.Meta
                            title={product.title}
                            description={
                              <>
                                {product.category && (
                                  <Text type="secondary" style={{ display: 'block', marginBottom: 4 }}>
                                    {product.category}
                                  </Text>
                                )}
                                <Text style={{ display: 'block', marginBottom: 8 }}>{cleanDescription}</Text>
                                {productCode && (
                                  <Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
                                    Product Code: {productCode}
                                  </Text>
                                )}
                                <Text type="secondary" style={{ display: 'block', fontSize: 12 }}>
                                  Supply Type: Wholesale / OEM
                                </Text>
                                <Text type="secondary" style={{ display: 'block', fontSize: 12, marginBottom: 12 }}>
                                  MOQ: Request Details
                                </Text>
                              </>
                            }
                          />
                          {/* No public pricing — guide buyers to establish contact (RFQ) */}
                          <Button
                            block
                            onClick={() =>
                              navigate(`/request-a-quote?product=${encodeURIComponent(product.slug)}`)
                            }
                            style={{
                              background: 'transparent',
                              borderColor: COLORS.charcoal,
                              color: COLORS.charcoal,
                              fontWeight: 600,
                            }}
                          >
                            Inquire
                          </Button>
                        </Card>
                      </Col>
                    )
                  })}
                </Row>
              </section>
            )}

            {/* OEM/ODM Customization & Sourcing (dedicated section — ChatGPT P0-3) */}
            <section style={{ marginBottom: 56 }}>
              <Title level={2} style={{ color: COLORS.charcoal, marginBottom: 8 }}>
                Customization &amp; Sourcing Solutions
              </Title>
              <Paragraph style={{ color: COLORS.charcoal, fontSize: 16, maxWidth: 820, marginBottom: 32 }}>
                We coordinate customization and sourcing across product selection, branding, and
                production — supporting retailers, distributors, and brand owners.
              </Paragraph>
              <Row gutter={[16, 16]}>
                {OEM_CAPABILITIES.map((cap) => (
                  <Col xs={24} sm={12} md={8} key={cap.title}>
                    <Card style={{ height: '100%' }}>
                      <Title level={4} style={{ color: COLORS.charcoal, marginTop: 0 }}>
                        {cap.title}
                      </Title>
                      <Text style={{ color: COLORS.charcoal }}>{cap.description}</Text>
                    </Card>
                  </Col>
                ))}
              </Row>
              {/* 4-step process */}
              <div style={{ marginTop: 32, display: 'flex', flexWrap: 'wrap', gap: 16, alignItems: 'center' }}>
                {OEM_PROCESS.map((p, i) => (
                  <React.Fragment key={p.step}>
                    <div style={{ textAlign: 'center', minWidth: 160 }}>
                      <div style={{ fontSize: 28, fontWeight: 700, color: COLORS.orange }}>{p.step}</div>
                      <div style={{ fontSize: 14, color: COLORS.charcoal }}>{p.label}</div>
                    </div>
                    {i < OEM_PROCESS.length - 1 && (
                      <div style={{ fontSize: 20, color: COLORS.orange }}>→</div>
                    )}
                  </React.Fragment>
                ))}
              </div>
              <Button
                size="large"
                onClick={() => navigate('/request-a-quote')}
                style={{
                  background: COLORS.orange,
                  borderColor: COLORS.orange,
                  color: '#FFFFFF',
                  fontWeight: 600,
                  marginTop: 32,
                }}
              >
                Discuss Your Custom Project
              </Button>
            </section>

            {/* Why work with Nuotao */}
            <section style={{ marginBottom: 56 }}>
              <Title level={2} style={{ color: COLORS.charcoal, marginBottom: 24 }}>
                Why Work with Nuotao
              </Title>
              <Row gutter={[16, 16]}>
                {WHY_POINTS.map((point) => (
                  <Col xs={24} sm={12} md={6} key={point.title}>
                    <Card style={{ height: '100%' }}>
                      <Title level={4} style={{ color: COLORS.charcoal, marginTop: 0 }}>
                        {point.title}
                      </Title>
                      <Text style={{ color: COLORS.charcoal }}>{point.description}</Text>
                    </Card>
                  </Col>
                ))}
              </Row>
            </section>

            {/* Manufacturing & Sourcing Capabilities (neutral — no unverified factory/location claims) */}
            <section style={{ marginBottom: 56 }}>
              <Title level={2} style={{ color: COLORS.charcoal, marginBottom: 8 }}>
                Manufacturing &amp; Sourcing Capabilities
              </Title>
              <Paragraph style={{ color: COLORS.charcoal, fontSize: 16, maxWidth: 820, marginBottom: 24 }}>
                We coordinate product development, manufacturing, and quality inspection so buyers
                get a dependable OEM/ODM sourcing experience — from concept through shipment.
              </Paragraph>
              <Row gutter={[16, 16]}>
                {[
                  {
                    title: 'Product Development',
                    desc: 'From concept and drawings to prototyping and sampling, built to your specifications.',
                    img: 'https://images.pexels.com/photos/3846205/pexels-photo-3846205.jpeg?auto=compress&cs=tinysrgb&w=600',
                  },
                  {
                    title: 'Manufacturing Coordination',
                    desc: 'We coordinate production across vetted manufacturing partners to match your volume and timeline.',
                    img: 'https://images.pexels.com/photos/1108101/pexels-photo-1108101.jpeg?auto=compress&cs=tinysrgb&w=600',
                  },
                  {
                    title: 'Quality Inspection',
                    desc: 'In-line and final inspection plus material and performance testing before shipment.',
                    img: 'https://images.pexels.com/photos/236705/pexels-photo-236705.jpeg?auto=compress&cs=tinysrgb&w=600',
                  },
                ].map((f) => (
                  <Col xs={24} sm={8} key={f.title}>
                    <Card
                      hoverable
                      cover={
                        <div style={{ height: 200, overflow: 'hidden' }}>
                          <img
                            src={f.img}
                            alt={`Illustrative manufacturing imagery — ${f.title}`}
                            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
                          />
                        </div>
                      }
                      style={{ height: '100%' }}
                    >
                      <Title level={3} style={{ color: COLORS.charcoal, marginTop: 0 }}>
                        {f.title}
                      </Title>
                      <Text style={{ color: COLORS.charcoal }}>{f.desc}</Text>
                    </Card>
                  </Col>
                ))}
              </Row>
              <Paragraph type="secondary" style={{ fontSize: 12, marginTop: 12 }}>
                Imagery shown is illustrative manufacturing imagery and does not depict specific
                Nuotao-owned or partner facilities.
              </Paragraph>
            </section>

            {/* Quality & Certifications */}
            <section style={{ marginBottom: 56 }}>
              <Title level={2} style={{ color: COLORS.charcoal, marginBottom: 8 }}>
                Quality &amp; Certifications
              </Title>
              <Paragraph style={{ color: COLORS.charcoal, fontSize: 16, maxWidth: 820, marginBottom: 24 }}>
                Strict quality management across development, material selection, production, and
                inspection — helping products meet the access requirements of target markets.
              </Paragraph>
              <Row gutter={[16, 16]}>
                {[
                  { title: 'Production Inspection', desc: 'In-line and final inspection on every batch before shipment.' },
                  { title: 'Product Testing', desc: 'Material and performance testing against target-market requirements.' },
                  { title: 'Compliance Documentation', desc: 'Documentation support to help products meet market access rules.' },
                ].map((item) => (
                  <Col xs={24} sm={8} key={item.title}>
                    <Card style={{ height: '100%' }}>
                      <Title level={4} style={{ color: COLORS.charcoal, marginTop: 0 }}>
                        {item.title}
                      </Title>
                      <Text style={{ color: COLORS.charcoal }}>{item.desc}</Text>
                    </Card>
                  </Col>
                ))}
              </Row>
            </section>

            {/* Who We Serve — target buyer profiles (not existing-client testimonials) */}
            <section style={{ marginBottom: 56 }}>
              <Title level={2} style={{ color: COLORS.charcoal, marginBottom: 8 }}>
                Who We Serve
              </Title>
              <Paragraph style={{ color: COLORS.charcoal, fontSize: 16, maxWidth: 820, marginBottom: 24 }}>
                We work with B2B buyers across the outdoor category. These are the customer types
                we are built to support.
              </Paragraph>
              <Row gutter={[16, 16]}>
                {WHO_WE_SERVE.map((p) => (
                  <Col xs={24} sm={8} key={p.title}>
                    <Card style={{ height: '100%' }}>
                      <Title level={4} style={{ color: COLORS.charcoal, marginTop: 0 }}>
                        {p.title}
                      </Title>
                      <Text style={{ color: COLORS.charcoal }}>{p.description}</Text>
                    </Card>
                  </Col>
                ))}
              </Row>
            </section>

            {/* Business cooperation */}
            <section>
              <Card
                style={{
                  background: COLORS.white,
                  border: 'none',
                  borderLeft: `6px solid ${COLORS.forest}`,
                }}
                bodyStyle={{ padding: '40px 32px' }}
              >
                <Title level={2} style={{ color: COLORS.charcoal, marginTop: 0 }}>
                  Business Cooperation
                </Title>
                <Paragraph style={{ color: COLORS.charcoal, fontSize: 16, maxWidth: 720 }}>
                  We collaborate with retailers, distributors, and e-commerce sellers looking for
                  reliable outdoor product supply. Tell us about your business and the products you
                  are interested in, and we will discuss how we can support your sourcing needs.
                </Paragraph>
                <Button
                  size="large"
                  onClick={() => navigate('/request-a-quote')}
                  style={{ background: COLORS.forest, borderColor: COLORS.forest, color: '#FFFFFF', fontWeight: 600 }}
                >
                  Contact Us / Send an Enquiry
                </Button>
              </Card>
            </section>
          </>
        )}
      </div>
    </PublicLayout>
  )
}
